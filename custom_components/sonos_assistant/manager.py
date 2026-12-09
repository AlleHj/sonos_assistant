# Version: 2026-12-08 - Kärnmotor med asynkron FIFO-kö, Snapshot & Restore och händelsestyrd uppspelning
"""Kärnmotor för Sonos Assistant: meddelandekö, Snapshot/Restore, nattläge och TTS/media."""

from __future__ import annotations

import asyncio
import datetime
import logging
import random
from collections.abc import Callable, Coroutine
from copy import deepcopy
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    STATE_ON,
    STATE_PLAYING,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_SPOKEN_TEXT,
    ATTR_TIDPUNKT,
    CONF_CACHE_AI_TTS,
    CONF_CHIME_ENABLED,
    CONF_CHIME_MEDIA_ID,
    CONF_CHIME_MEDIA_TYPE,
    CONF_CLOUD_TTS_ENTITY,
    CONF_DEFAULT_SPEAKER,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_GEMINI_TIMEOUT,
    CONF_MUSIC_LIBRARY_PATH,
    CONF_MUTE_SWITCH_ENTITY,
    CONF_NIGHT_MODE_ENABLED,
    CONF_NIGHT_MODE_END,
    CONF_NIGHT_MODE_START,
    CONF_NIGHT_MODE_VOLUME,
    CONF_PERSONAS,
    CONF_PLAYBACK_TIMEOUT,
    CONF_RADIO_CHANNELS,
    CONF_SOUNDBAR_CAST,
    CONF_SOUNDBAR_CONTROL,
    CONF_START_TIMEOUT,
    DEFAULT_CACHE_AI_TTS,
    DEFAULT_CHIME_ENABLED,
    DEFAULT_CHIME_MEDIA_TYPE,
    DEFAULT_CLOUD_TTS_ENTITY,
    DEFAULT_GEMINI_TIMEOUT,
    DEFAULT_MUSIC_LIBRARY_PATH,
    DEFAULT_NIGHT_MODE_ENABLED,
    DEFAULT_NIGHT_MODE_END,
    DEFAULT_NIGHT_MODE_START,
    DEFAULT_NIGHT_MODE_VOLUME,
    DEFAULT_PERSONAS,
    DEFAULT_PLAYBACK_TIMEOUT,
    DEFAULT_RADIO_CHANNELS,
    DEFAULT_START_TIMEOUT,
    DEFAULT_TTS_ENTITY,
    DEFAULT_VOLUME_PERCENT,
    DOMAIN,
    PERSONA_RANDOM_ALIASES,
    PERSONA_RANDOM_OPTION,
    PersonaDict,
    RadioChannelDict,
)
from .gemini import async_generate_ai_message

_LOGGER = logging.getLogger(__name__)

_ACTIVE_CAST_STATES: frozenset[str] = frozenset(
    {STATE_PLAYING, "buffering", STATE_ON, "idle"}
)
_PLAYING_OR_BUFFERING: frozenset[str] = frozenset({STATE_PLAYING, "buffering"})

type _QueueJob = tuple[
    Callable[[], Coroutine[Any, Any, None]],
    asyncio.Future[None],
]


def _truncate_state(text: str, max_len: int = 255) -> str:
    """Trunkera text säkert så att Home Assistants 255-teckensgräns för entitetstillstånd aldrig överskrids."""
    if len(text) <= max_len:
        return text
    return f"{text[: max_len - 3]}..."


def _parse_time_or_default(raw_value: Any, fallback: datetime.time) -> datetime.time:
    """Tolka en tidssträng (HH:MM eller HH:MM:SS) och fall tillbaka till standardtid vid fel."""
    if isinstance(raw_value, datetime.time):
        return raw_value
    if isinstance(raw_value, str) and raw_value.strip():
        parsed = dt_util.parse_time(raw_value.strip())
        if parsed is not None:
            return parsed
    return fallback


class _PlaybackCycleWatcher:
    """Händelsestyrd lyssnare som fångar start och slut på en mediaspelares uppspelningscykel."""

    def __init__(self, hass: HomeAssistant, entity_id: str) -> None:
        """Initiera händelseflaggor och registrera tillståndslyssnare före tjänsteanropet."""
        self._hass = hass
        self._entity_id = entity_id
        self.started_event = asyncio.Event()
        self.finished_event = asyncio.Event()
        self._unsub: Callable[[], None] | None = async_track_state_change_event(
            hass, [entity_id], self._async_on_state_change
        )

    @callback
    def _async_on_state_change(self, event: Event[EventStateChangedData]) -> None:
        """Reagera direkt när mediaspelaren går in i eller lämnar uppspelningsläge."""
        new_state = event.data.get("new_state")
        if new_state is None:
            return
        state_val = new_state.state
        if state_val == STATE_PLAYING:
            self.started_event.set()
        elif self.started_event.is_set() and state_val not in _PLAYING_OR_BUFFERING:
            self.finished_event.set()

    async def async_wait(self, start_timeout: float, playback_timeout: float) -> None:
        """Invänta först att uppspelning startar och därefter att den avslutas med säkra timeouts."""
        try:
            started = False
            try:
                async with asyncio.timeout(start_timeout):
                    await self.started_event.wait()
                    started = True
            except TimeoutError:
                # Kontrollera om spelaren redan befinner sig i playing/buffering
                cur = self._hass.states.get(self._entity_id)
                if cur is not None and cur.state in _PLAYING_OR_BUFFERING:
                    self.started_event.set()
                    started = True
                else:
                    _LOGGER.debug(
                        "Start-timeout (%s s) passerades för %s utan registrerat playing-tillstånd.",
                        start_timeout,
                        self._entity_id,
                    )

            if started and not self.finished_event.is_set():
                # Om spelaren redan hunnit lämna playing/buffering är vi klara direkt
                cur = self._hass.states.get(self._entity_id)
                if cur is not None and cur.state not in _PLAYING_OR_BUFFERING:
                    return
                try:
                    async with asyncio.timeout(playback_timeout):
                        await self.finished_event.wait()
                except TimeoutError:
                    _LOGGER.warning(
                        "Uppspelningstimeout (%s s) nåddes för %s; fortsätter till återställning.",
                        playback_timeout,
                        self._entity_id,
                    )
        finally:
            self.close()

    @callback
    def close(self) -> None:
        """Avregistrera tillståndslyssnaren så att inga referenser läcker."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None


class SonosAssistantManager:
    """Central koordinerings- och uppspelningsmotor för Sonos Assistant."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry[Any]) -> None:
        """Initiera manager, standardtillstånd och asynkron meddelandekö."""
        self.hass = hass
        self.entry = entry

        # Timeout-parametrar som läses från konfigurationen (och kan sänkas i enhetstester)
        cfg = dict(entry.data) | dict(entry.options)
        self.start_timeout: float = float(
            cfg.get(CONF_START_TIMEOUT, DEFAULT_START_TIMEOUT)
        )
        self.playback_timeout: float = float(
            cfg.get(CONF_PLAYBACK_TIMEOUT, DEFAULT_PLAYBACK_TIMEOUT)
        )
        self.gemini_timeout: float = float(
            cfg.get(CONF_GEMINI_TIMEOUT, DEFAULT_GEMINI_TIMEOUT)
        )

        # Dashboard-tillstånd som synkroniseras med plattformsentiteterna
        self.mute_enabled: bool = False
        self.ai_rewrite_enabled: bool = True
        self.selected_persona: str = PERSONA_RANDOM_OPTION
        channels = self.radio_channels
        self.selected_radio_channel: str = channels[0]["name"] if channels else ""
        self.default_volume_percent: int = DEFAULT_VOLUME_PERCENT

        # Tillstånd för sensorn "Senaste meddelande"
        self.last_message_state: str | None = None
        self.last_message_attributes: dict[str, str | None] = {
            ATTR_SPOKEN_TEXT: None,
            ATTR_ORIGINAL_MESSAGE: None,
            ATTR_PERSONA: None,
            ATTR_SPEAKER: None,
            ATTR_TIDPUNKT: None,
        }

        # Minne för icke-upprepande slumpval (anti-repeat)
        self._last_random_radio_name: str | None = None
        self._last_random_persona_id: str | None = None

        # Prenumeranter (dashboard-entiteter) och asynkron FIFO-kö
        self._listeners: list[Callable[[], None]] = []
        self._queue: asyncio.Queue[_QueueJob] = asyncio.Queue()
        self._worker_task: asyncio.Task[None] | None = None

    @property
    def config(self) -> dict[str, Any]:
        """Returnera sammanslagen konfiguration där entry.options har företräde."""
        return dict(self.entry.data) | dict(self.entry.options)

    @property
    def radio_channels(self) -> list[RadioChannelDict]:
        """Returnera listan med konfigurerade radiokanaler."""
        raw = self.config.get(CONF_RADIO_CHANNELS)
        if isinstance(raw, list) and raw:
            return deepcopy(raw)
        return deepcopy(DEFAULT_RADIO_CHANNELS)

    @property
    def personas(self) -> list[PersonaDict]:
        """Returnera listan med konfigurerade AI-personligheter."""
        raw = self.config.get(CONF_PERSONAS)
        if isinstance(raw, list) and raw:
            return deepcopy(raw)
        return deepcopy(DEFAULT_PERSONAS)

    @property
    def queue_size(self) -> int:
        """Returnera aktuellt antal väntande meddelanden i FIFO-kön."""
        return self._queue.qsize()

    @callback
    def async_start(self) -> None:
        """Starta den asynkrona bakgrundsarbetaren för meddelandekön."""
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = self.entry.async_create_background_task(
                self.hass,
                self._async_queue_worker(),
                f"{DOMAIN}_message_queue",
            )

    @callback
    def async_stop(self) -> None:
        """Stoppa meddelandekön och avbryt eventuella väntande jobb vid urladdning."""
        if self._worker_task is not None and not self._worker_task.done():
            self._worker_task.cancel()
        self._worker_task = None

        # Rensa väntande futures i kön så ingen anropare fastnar vid omladdning
        while not self._queue.empty():
            try:
                _, fut = self._queue.get_nowait()
                if not fut.done():
                    fut.cancel()
                self._queue.task_done()
            except asyncio.QueueEmpty:
                break

    @callback
    def register_listener(
        self, update_callback: Callable[[], None]
    ) -> Callable[[], None]:
        """Registrera en entitetslyssnare och returnera en avregistreringsfunktion."""
        self._listeners.append(update_callback)

        @callback
        def _unsub() -> None:
            if update_callback in self._listeners:
                self._listeners.remove(update_callback)

        return _unsub

    @callback
    def notify_listeners(self) -> None:
        """Underrätta alla registrerade dashboard-entiteter om tillståndsändring."""
        for listener in list(self._listeners):
            listener()

    async def _async_queue_worker(self) -> None:
        """Bearbeta köade utrop strikt sekventiellt i FIFO-ordning."""
        while True:
            job_factory, fut = await self._queue.get()
            try:
                if not fut.cancelled():
                    await job_factory()
                    if not fut.done():
                        fut.set_result(None)
            except Exception as err:
                if not fut.done():
                    fut.set_exception(err)
                else:
                    _LOGGER.exception("Fel vid exekvering av köat ljudutrop.")
            finally:
                self._queue.task_done()

    async def _async_enqueue_job(
        self, job_factory: Callable[[], Coroutine[Any, Any, None]]
    ) -> None:
        """Lägg ett utrop i FIFO-kön och invänta att det slutförts utan kollisioner."""
        self.async_start()
        fut: asyncio.Future[None] = self.hass.loop.create_future()
        await self._queue.put((job_factory, fut))
        await fut

    async def async_wait_for_state_in(
        self,
        entity_id: str,
        target_states: frozenset[str],
        timeout_seconds: float,
        pre_action: Callable[[], Coroutine[Any, Any, Any]] | None = None,
    ) -> bool:
        """Kör valfri åtgärd och invänta händelsestyrt att entiteten når ett måltillstånd."""
        matched = asyncio.Event()

        @callback
        def _on_change(event: Event[EventStateChangedData]) -> None:
            new_state = event.data.get("new_state")
            if new_state is not None and new_state.state in target_states:
                matched.set()

        unsub = async_track_state_change_event(self.hass, [entity_id], _on_change)
        try:
            if pre_action is not None:
                await pre_action()

            current = self.hass.states.get(entity_id)
            if current is not None and current.state in target_states:
                return True

            try:
                async with asyncio.timeout(timeout_seconds):
                    await matched.wait()
                return True
            except TimeoutError:
                _LOGGER.debug(
                    "Timeout (%s s) vid väntan på tillstånd %s för %s.",
                    timeout_seconds,
                    sorted(target_states),
                    entity_id,
                )
                return False
        finally:
            unsub()

    def compute_playback_timeout(
        self, spoken_text: str = "", speed: float = 1.0
    ) -> float:
        """Beräkna en smart säkerhetstimeout baserad på meddelandets textlängd och talhastighet."""
        safe_speed = max(0.25, float(speed))
        # Svenskt tal ligger normalt runt ~12 tecken/sekund vid speed 1.0 + 8 s buffert för TTS-generering
        estimated = (len(spoken_text) / (12.0 * safe_speed)) + 8.0
        min_floor = min(10.0, self.playback_timeout)
        return min(self.playback_timeout, max(min_floor, estimated))

    def is_muted(self, *, ignore_mute_switch: bool = False) -> bool:
        """Kontrollera om internt tyst läge eller extern Stör ej-brytare blockerar uppspelning."""
        if ignore_mute_switch:
            return False
        if self.mute_enabled:
            _LOGGER.info("Sonos Assistant: Internt tyst läge är PÅ; hoppar över ljud.")
            return True

        ext_switch = self.config.get(CONF_MUTE_SWITCH_ENTITY)
        if isinstance(ext_switch, str) and ext_switch.strip():
            state_obj = self.hass.states.get(ext_switch.strip())
            if state_obj is None or state_obj.state in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                _LOGGER.debug(
                    "Extern Stör ej-brytare %s är ej tillgänglig; tillåter uppspelning.",
                    ext_switch,
                )
                return False
            if state_obj.state == STATE_ON:
                _LOGGER.info(
                    "Sonos Assistant: Extern Stör ej-brytare (%s) är PÅ; hoppar över ljud.",
                    ext_switch,
                )
                return True

        return False

    def is_night_mode_active(self) -> bool:
        """Kontrollera om tidsstyrt nattläge är aktivt vid aktuell lokal tidpunkt."""
        if not bool(
            self.config.get(CONF_NIGHT_MODE_ENABLED, DEFAULT_NIGHT_MODE_ENABLED)
        ):
            return False

        start_time = _parse_time_or_default(
            self.config.get(CONF_NIGHT_MODE_START, DEFAULT_NIGHT_MODE_START),
            datetime.time(22, 0),
        )
        end_time = _parse_time_or_default(
            self.config.get(CONF_NIGHT_MODE_END, DEFAULT_NIGHT_MODE_END),
            datetime.time(7, 0),
        )
        now_time = dt_util.now().time()

        # Hantera både intervall inom samma dygn och intervall över midnatt
        if start_time <= end_time:
            return start_time <= now_time < end_time
        return now_time >= start_time or now_time < end_time

    def resolve_volume(
        self,
        volume_level: float | str | None,
        *,
        ignore_mute_switch: bool = False,
    ) -> float:
        """Beräkna målnivå för volym (0.0–1.0) med hänsyn till standardvolym och nattläge."""
        if volume_level is None:
            vol = max(0.0, min(1.0, self.default_volume_percent / 100.0))
        else:
            raw_vol = float(volume_level)
            if not 0.0 <= raw_vol <= 1.0:
                _LOGGER.warning(
                    "Volymvärde %s ligger utanför 0.0–1.0; begränsas säkert.",
                    volume_level,
                )
            vol = max(0.0, min(1.0, raw_vol))

        if not ignore_mute_switch and self.is_night_mode_active():
            night_pct = int(
                self.config.get(CONF_NIGHT_MODE_VOLUME, DEFAULT_NIGHT_MODE_VOLUME)
            )
            night_cap = max(0.0, min(1.0, night_pct / 100.0))
            if vol > night_cap:
                _LOGGER.debug(
                    "Nattläge aktivt: sänker volym från %.2f till %.2f.",
                    vol,
                    night_cap,
                )
                vol = night_cap

        return vol

    def resolve_speakers(
        self,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        *,
        prefer_soundbar: bool = False,
    ) -> list[str]:
        """Fastställ deduplicerad lista med målhögtalare utifrån anropsdata eller konfiguration."""
        resolved: list[str] = []

        for source in (sonos_entity_id, target_entities):
            if isinstance(source, str):
                for item in source.split(","):
                    cleaned = item.strip()
                    if cleaned and cleaned not in resolved:
                        resolved.append(cleaned)
            elif isinstance(source, list):
                for item in source:
                    if isinstance(item, str):
                        cleaned = item.strip()
                        if cleaned and cleaned not in resolved:
                            resolved.append(cleaned)

        if resolved:
            return resolved

        if prefer_soundbar:
            sb_cast = self.config.get(CONF_SOUNDBAR_CAST)
            if isinstance(sb_cast, str) and sb_cast.strip():
                return [sb_cast.strip()]

        default_spk = self.config.get(CONF_DEFAULT_SPEAKER)
        if isinstance(default_spk, str) and default_spk.strip():
            return [default_spk.strip()]

        if not prefer_soundbar:
            sb_cast = self.config.get(CONF_SOUNDBAR_CAST)
            if isinstance(sb_cast, str) and sb_cast.strip():
                return [sb_cast.strip()]

        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_speaker_configured",
        )

    def choose_random_radio_channel(self) -> RadioChannelDict:
        """Välj en slumpmässig radiokanal utan att upprepa samma kanal två gånger i rad."""
        channels = self.radio_channels
        if not channels:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="no_radio_channels",
            )
        candidates = channels
        if len(channels) > 1 and self._last_random_radio_name is not None:
            filtered = [
                ch for ch in channels if ch["name"] != self._last_random_radio_name
            ]
            if filtered:
                candidates = filtered

        chosen = random.choice(candidates)
        self._last_random_radio_name = chosen["name"]
        return chosen

    def get_radio_channel_by_name(self, channel_name: str) -> RadioChannelDict:
        """Hämta en specifik radiokanal via dess namn (skiftlägesokänsligt)."""
        wanted = channel_name.strip().lower()
        for channel in self.radio_channels:
            if channel["name"].strip().lower() == wanted:
                return channel
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="channel_not_found",
            translation_placeholders={"channel": channel_name},
        )

    def resolve_persona(self, requested_persona: str | None = None) -> PersonaDict:
        """Välj specifik eller slumpmässig AI-personlighet (utan att upprepa samma två gånger i rad)."""
        personas = self.personas
        desired = (
            requested_persona.strip()
            if isinstance(requested_persona, str) and requested_persona.strip()
            else self.selected_persona.strip()
        )

        if not desired or desired.lower() in PERSONA_RANDOM_ALIASES:
            candidates = personas
            if len(personas) > 1 and self._last_random_persona_id is not None:
                filtered = [
                    p for p in personas if p["id"] != self._last_random_persona_id
                ]
                if filtered:
                    candidates = filtered
            chosen = random.choice(candidates)
            self._last_random_persona_id = chosen["id"]
            return chosen

        wanted_lower = desired.lower()
        for persona in personas:
            if persona["id"].lower() == wanted_lower:
                self._last_random_persona_id = persona["id"]
                return persona

        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="persona_not_found",
            translation_placeholders={"persona": desired},
        )

    @callback
    def _record_last_message(
        self,
        *,
        spoken_text: str,
        original_message: str,
        persona_id: str,
        speakers: list[str],
    ) -> None:
        """Uppdatera tillstånd och attribut för sensorn Senaste meddelande och notifiera entiteter."""
        self.last_message_state = _truncate_state(spoken_text)
        self.last_message_attributes = {
            ATTR_SPOKEN_TEXT: spoken_text,
            ATTR_ORIGINAL_MESSAGE: original_message,
            ATTR_PERSONA: persona_id,
            ATTR_SPEAKER: ", ".join(speakers),
            ATTR_TIDPUNKT: dt_util.now().isoformat(),
        }
        self.notify_listeners()

    async def _async_prepare_speaker_group(self, speakers: list[str]) -> None:
        """Separera enskild högtalare (unjoin) eller gruppera flera högtalare (join) för multi-room."""
        if len(speakers) == 1:
            if self.hass.services.has_service("media_player", "unjoin"):
                await self.hass.services.async_call(
                    "media_player",
                    "unjoin",
                    {ATTR_ENTITY_ID: speakers[0]},
                    blocking=True,
                )
        elif len(speakers) > 1 and self.hass.services.has_service(
            "media_player", "join"
        ):
            await self.hass.services.async_call(
                "media_player",
                "join",
                {
                    ATTR_ENTITY_ID: speakers[0],
                    "group_members": speakers[1:],
                },
                blocking=True,
            )

    async def _async_set_volume_for_speakers(
        self, speakers: list[str], volume: float
    ) -> None:
        """Sätt uppspelningsvolym på samtliga målhögtalare."""
        if not self.hass.services.has_service("media_player", "volume_set"):
            return
        await self.hass.services.async_call(
            "media_player",
            "volume_set",
            {ATTR_ENTITY_ID: speakers, "volume_level": volume},
            blocking=True,
        )

    async def _async_play_optional_chime(
        self, lead_speaker: str, chime_override: bool | None
    ) -> None:
        """Spela upp valfri försignal (chime) före TTS och invänta händelsestyrt att den avslutas."""
        enabled = (
            chime_override
            if chime_override is not None
            else bool(self.config.get(CONF_CHIME_ENABLED, DEFAULT_CHIME_ENABLED))
        )
        media_id = str(self.config.get(CONF_CHIME_MEDIA_ID) or "").strip()
        if not enabled or not media_id:
            return
        if not self.hass.services.has_service("media_player", "play_media"):
            return

        media_type = (
            str(
                self.config.get(CONF_CHIME_MEDIA_TYPE) or DEFAULT_CHIME_MEDIA_TYPE
            ).strip()
            or DEFAULT_CHIME_MEDIA_TYPE
        )
        watcher = _PlaybackCycleWatcher(self.hass, lead_speaker)
        try:
            await self.hass.services.async_call(
                "media_player",
                "play_media",
                {
                    ATTR_ENTITY_ID: lead_speaker,
                    "media_content_type": media_type,
                    "media_content_id": media_id,
                },
                blocking=True,
            )
            await watcher.async_wait(
                self.start_timeout, min(15.0, self.playback_timeout)
            )
        finally:
            watcher.close()

    # --- Publika åtgärder för de 5 tjänsterna och dashboard-entiteterna ---

    async def async_play_random_radio(
        self,
        *,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        volume_level: float | str | None = None,
        ignore_mute_switch: bool = False,
        channel_name: str | None = None,
    ) -> None:
        """Spela en slumpmässig (eller namngiven) radiokanal på vald högtalare eller multi-room."""
        if self.is_muted(ignore_mute_switch=ignore_mute_switch):
            return

        speakers = self.resolve_speakers(sonos_entity_id, target_entities)
        volume = self.resolve_volume(
            volume_level, ignore_mute_switch=ignore_mute_switch
        )

        if isinstance(channel_name, str) and channel_name.strip():
            channel = self.get_radio_channel_by_name(channel_name)
            self._last_random_radio_name = channel["name"]
        else:
            channel = self.choose_random_radio_channel()

        self.selected_radio_channel = channel["name"]
        self.notify_listeners()

        await self._async_prepare_speaker_group(speakers)
        await self._async_set_volume_for_speakers(speakers, volume)

        target_for_play: str | list[str] = (
            speakers[0]
            if len(speakers) > 1
            and self.hass.services.has_service("media_player", "join")
            else (speakers[0] if len(speakers) == 1 else speakers)
        )
        await self.hass.services.async_call(
            "media_player",
            "play_media",
            {
                ATTR_ENTITY_ID: target_for_play,
                "media_content_type": channel.get("media_content_type", "music"),
                "media_content_id": channel["media_content_id"],
            },
            blocking=True,
        )

    async def async_play_music_file(
        self,
        *,
        filename: str,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        volume_level: float | str | None = None,
        ignore_mute_switch: bool = False,
    ) -> None:
        """Spela upp en musikfil från CIFS/SMB- eller media-source-sökväg."""
        if self.is_muted(ignore_mute_switch=ignore_mute_switch):
            return

        cleaned_file = filename.strip()
        if not cleaned_file:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_filename",
            )

        speakers = self.resolve_speakers(sonos_entity_id, target_entities)
        volume = self.resolve_volume(
            volume_level, ignore_mute_switch=ignore_mute_switch
        )

        if "://" in cleaned_file:
            full_media_id = cleaned_file
        else:
            base_path = (
                str(
                    self.config.get(CONF_MUSIC_LIBRARY_PATH, DEFAULT_MUSIC_LIBRARY_PATH)
                ).strip()
                or DEFAULT_MUSIC_LIBRARY_PATH
            )
            full_media_id = f"{base_path.rstrip('/')}/{cleaned_file.lstrip('/')}"

        await self._async_prepare_speaker_group(speakers)
        await self._async_set_volume_for_speakers(speakers, volume)

        target_for_play: str | list[str] = (
            speakers[0]
            if len(speakers) > 1
            and self.hass.services.has_service("media_player", "join")
            else (speakers[0] if len(speakers) == 1 else speakers)
        )
        await self.hass.services.async_call(
            "media_player",
            "play_media",
            {
                ATTR_ENTITY_ID: target_for_play,
                "media_content_type": "music",
                "media_content_id": full_media_id,
            },
            blocking=True,
        )

    async def _async_execute_sonos_tts(
        self,
        *,
        speakers: list[str],
        volume: float,
        spoken_text: str,
        original_message: str,
        tts_entity: str,
        tts_options: dict[str, Any] | None,
        tts_language: str | None,
        persona_label: str,
        restore_state: bool,
        chime: bool | None,
        cache_tts: bool = True,
    ) -> None:
        """Exekvera ett TTS-utrop på Sonos/standardhögtalare med Smart Snapshot & Restore."""
        has_sonos_snapshot = self.hass.services.has_service(
            "sonos", "snapshot"
        ) and self.hass.services.has_service("sonos", "restore")
        saved_volumes: dict[str, float] = {}

        if restore_state:
            if has_sonos_snapshot:
                await self.hass.services.async_call(
                    "sonos",
                    "snapshot",
                    {ATTR_ENTITY_ID: speakers, "with_group": True},
                    blocking=True,
                )
            else:
                for spk in speakers:
                    st = self.hass.states.get(spk)
                    if st is not None and st.attributes.get("volume_level") is not None:
                        saved_volumes[spk] = float(st.attributes["volume_level"])

        try:
            await self._async_prepare_speaker_group(speakers)
            await self._async_set_volume_for_speakers(speakers, volume)
            await self._async_play_optional_chime(speakers[0], chime)

            media_target: str | list[str] = (
                speakers[0]
                if len(speakers) > 1
                and self.hass.services.has_service("media_player", "join")
                else (speakers[0] if len(speakers) == 1 else speakers)
            )
            service_data: dict[str, Any] = {
                ATTR_ENTITY_ID: tts_entity,
                "media_player_entity_id": media_target,
                "message": spoken_text,
                "cache": cache_tts,
            }
            if tts_language:
                service_data["language"] = tts_language
            if tts_options:
                service_data["options"] = tts_options

            speed_val = float(tts_options.get("speed", 1.0)) if tts_options else 1.0
            smart_timeout = self.compute_playback_timeout(spoken_text, speed_val)

            watcher = _PlaybackCycleWatcher(self.hass, speakers[0])
            try:
                await self.hass.services.async_call(
                    "tts",
                    "speak",
                    service_data,
                    blocking=True,
                )
                await watcher.async_wait(self.start_timeout, smart_timeout)
            finally:
                watcher.close()

            self._record_last_message(
                spoken_text=spoken_text,
                original_message=original_message,
                persona_id=persona_label,
                speakers=speakers,
            )
        finally:
            if restore_state:
                if has_sonos_snapshot:
                    await self.hass.services.async_call(
                        "sonos",
                        "restore",
                        {ATTR_ENTITY_ID: speakers, "with_group": True},
                        blocking=True,
                    )
                elif saved_volumes and self.hass.services.has_service(
                    "media_player", "volume_set"
                ):
                    for spk, old_vol in saved_volumes.items():
                        await self.hass.services.async_call(
                            "media_player",
                            "volume_set",
                            {ATTR_ENTITY_ID: spk, "volume_level": old_vol},
                            blocking=True,
                        )

    async def _async_execute_soundbar_cast_tts(
        self,
        *,
        cast_entity: str,
        control_entity: str | None,
        volume: float,
        spoken_text: str,
        original_message: str,
        voice: str,
        gender: str,
        pitch: float,
        speed: float,
        persona_label: str,
        restore_state: bool,
        chime: bool | None,
        cache_tts: bool = True,
    ) -> None:
        """Exekvera ett TTS-utrop via Soundbar Kontroll + Google Cast-paret helt händelsestyrt."""
        old_volume = 0.15
        vol_source_id = (
            control_entity
            if isinstance(control_entity, str) and control_entity.strip()
            else cast_entity
        )
        vol_state = self.hass.states.get(vol_source_id)
        if (
            vol_state is not None
            and vol_state.attributes.get("volume_level") is not None
        ):
            old_volume = float(vol_state.attributes["volume_level"])
            if old_volume == 0.0:
                old_volume = 0.10

        tts_entity = (
            str(
                self.config.get(CONF_CLOUD_TTS_ENTITY)
                or self.config.get(CONF_DEFAULT_TTS_ENTITY)
                or DEFAULT_CLOUD_TTS_ENTITY
            ).strip()
            or DEFAULT_CLOUD_TTS_ENTITY
        )

        try:
            if self.hass.services.has_service("media_player", "turn_on"):
                await self.async_wait_for_state_in(
                    cast_entity,
                    _ACTIVE_CAST_STATES,
                    self.start_timeout,
                    pre_action=lambda: self.hass.services.async_call(
                        "media_player",
                        "turn_on",
                        {ATTR_ENTITY_ID: cast_entity},
                        blocking=True,
                    ),
                )

            await self._async_set_volume_for_speakers([cast_entity], volume)
            await self._async_play_optional_chime(cast_entity, chime)

            smart_timeout = self.compute_playback_timeout(spoken_text, speed)
            watcher = _PlaybackCycleWatcher(self.hass, cast_entity)
            try:
                await self.hass.services.async_call(
                    "tts",
                    "speak",
                    {
                        ATTR_ENTITY_ID: tts_entity,
                        "media_player_entity_id": cast_entity,
                        "message": spoken_text,
                        "language": "sv-SE",
                        "cache": cache_tts,
                        "options": {
                            "voice": voice,
                            "gender": gender,
                            "encoding": "mp3",
                            "speed": speed,
                            "pitch": pitch,
                            "gain": -1.0,
                        },
                    },
                    blocking=True,
                )
                await watcher.async_wait(self.start_timeout, smart_timeout)
            finally:
                watcher.close()

            self._record_last_message(
                spoken_text=spoken_text,
                original_message=original_message,
                persona_id=persona_label,
                speakers=[cast_entity],
            )
        finally:
            if restore_state:
                await self._async_set_volume_for_speakers([cast_entity], old_volume)
                if self.hass.services.has_service("media_player", "turn_off"):
                    await self.hass.services.async_call(
                        "media_player",
                        "turn_off",
                        {ATTR_ENTITY_ID: cast_entity},
                        blocking=True,
                    )

    async def async_speak_message(
        self,
        *,
        text_message: str,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        volume_level: float | str | None = None,
        ignore_mute_switch: bool = False,
        restore_state: bool = True,
        persona: str | None = None,
        chime: bool | None = None,
        tts_entity_id: str | None = None,
    ) -> None:
        """Köa och läs upp ett TTS-meddelande på en eller flera Sonos-/mediaspelare."""
        if self.is_muted(ignore_mute_switch=ignore_mute_switch):
            return

        cleaned_msg = text_message.strip()
        if not cleaned_msg:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_message",
            )

        speakers = self.resolve_speakers(sonos_entity_id, target_entities)
        volume = self.resolve_volume(
            volume_level, ignore_mute_switch=ignore_mute_switch
        )

        tts_options: dict[str, Any] | None = None
        tts_language: str | None = None
        persona_label = "standard"

        if isinstance(persona, str) and persona.strip():
            chosen_persona = self.resolve_persona(persona)
            persona_label = chosen_persona["id"]
            tts_entity = (
                tts_entity_id.strip()
                if isinstance(tts_entity_id, str) and tts_entity_id.strip()
                else str(
                    self.config.get(CONF_CLOUD_TTS_ENTITY) or DEFAULT_CLOUD_TTS_ENTITY
                ).strip()
            )
            tts_language = "sv-SE"
            tts_options = {
                "voice": chosen_persona["voice"],
                "gender": chosen_persona["gender"],
                "encoding": "mp3",
                "speed": chosen_persona["speed"],
                "pitch": chosen_persona["pitch"],
                "gain": -1.0,
            }
        else:
            tts_entity = (
                tts_entity_id.strip()
                if isinstance(tts_entity_id, str) and tts_entity_id.strip()
                else str(
                    self.config.get(CONF_DEFAULT_TTS_ENTITY) or DEFAULT_TTS_ENTITY
                ).strip()
            )

        await self._async_enqueue_job(
            lambda: self._async_execute_sonos_tts(
                speakers=speakers,
                volume=volume,
                spoken_text=cleaned_msg,
                original_message=cleaned_msg,
                tts_entity=tts_entity,
                tts_options=tts_options,
                tts_language=tts_language,
                persona_label=persona_label,
                restore_state=restore_state,
                chime=chime,
            )
        )

    async def async_speak_message_soundbar(
        self,
        *,
        text_message: str,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        volume_level: float | str | None = None,
        voice: str = "sv-SE-Wavenet-A",
        gender: str = "female",
        pitch: float = 0.0,
        speed: float = 1.0,
        persona_id: str = "okänd",
        persona: str | None = None,
        restore_state: bool = True,
        ignore_mute_switch: bool = False,
        chime: bool | None = None,
        original_message: str | None = None,
        cache_tts: bool = True,
    ) -> None:
        """Köa och läs upp meddelande på Soundbar Cast-paret eller valda målhögtalare."""
        if self.is_muted(ignore_mute_switch=ignore_mute_switch):
            return

        cleaned_msg = text_message.strip()
        if not cleaned_msg:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_message",
            )

        if isinstance(persona, str) and persona.strip():
            chosen = self.resolve_persona(persona)
            voice = chosen["voice"]
            gender = chosen["gender"]
            pitch = chosen["pitch"]
            speed = chosen["speed"]
            persona_id = chosen["id"]

        speakers = self.resolve_speakers(
            sonos_entity_id, target_entities, prefer_soundbar=True
        )
        volume = self.resolve_volume(
            volume_level, ignore_mute_switch=ignore_mute_switch
        )
        orig_text = original_message if original_message is not None else cleaned_msg

        configured_cast = str(self.config.get(CONF_SOUNDBAR_CAST) or "").strip()
        configured_ctrl = str(self.config.get(CONF_SOUNDBAR_CONTROL) or "").strip()

        # Om målet är det konfigurerade Soundbar Cast-paret körs Cast turn_on/turn_off-flödet
        if len(speakers) == 1 and configured_cast and speakers[0] == configured_cast:
            await self._async_enqueue_job(
                lambda: self._async_execute_soundbar_cast_tts(
                    cast_entity=configured_cast,
                    control_entity=configured_ctrl or None,
                    volume=volume,
                    spoken_text=cleaned_msg,
                    original_message=orig_text,
                    voice=voice,
                    gender=gender,
                    pitch=pitch,
                    speed=speed,
                    persona_label=persona_id,
                    restore_state=restore_state,
                    chime=chime,
                    cache_tts=cache_tts,
                )
            )
            return

        # Annars (t.ex. Sonos eller multi-room) körs Smart Sonos Snapshot & Restore med samma röstoptions
        cloud_tts = (
            str(
                self.config.get(CONF_CLOUD_TTS_ENTITY)
                or self.config.get(CONF_DEFAULT_TTS_ENTITY)
                or DEFAULT_CLOUD_TTS_ENTITY
            ).strip()
            or DEFAULT_CLOUD_TTS_ENTITY
        )
        await self._async_enqueue_job(
            lambda: self._async_execute_sonos_tts(
                speakers=speakers,
                volume=volume,
                spoken_text=cleaned_msg,
                original_message=orig_text,
                tts_entity=cloud_tts,
                tts_options={
                    "voice": voice,
                    "gender": gender,
                    "encoding": "mp3",
                    "speed": speed,
                    "pitch": pitch,
                    "gain": -1.0,
                },
                tts_language="sv-SE",
                persona_label=persona_id,
                restore_state=restore_state,
                chime=chime,
                cache_tts=cache_tts,
            )
        )

    async def async_ai_announcement(
        self,
        *,
        event_message: str,
        sonos_entity_id: str | list[str] | None = None,
        target_entities: str | list[str] | None = None,
        volume_level: float | str | None = None,
        override_ai: bool | None = None,
        persona: str | None = None,
        restore_state: bool = True,
        ignore_mute_switch: bool = False,
        chime: bool | None = None,
    ) -> None:
        """Utför ett AI-utrop med karaktärsröst och valfri Google Gemini-omskrivning."""
        if self.is_muted(ignore_mute_switch=ignore_mute_switch):
            return

        cleaned_event = event_message.strip()
        if not cleaned_event:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="invalid_message",
            )

        # Verifiera målhögtalare tidigt så fel upptäcks före eventuellt API-anrop
        _ = self.resolve_speakers(
            sonos_entity_id, target_entities, prefer_soundbar=True
        )
        chosen_persona = self.resolve_persona(persona)

        # Om override_ai inte skickats in i anropet styr switch-entiteten "AI-omskrivning aktiv"
        effective_override = (
            override_ai if override_ai is not None else (not self.ai_rewrite_enabled)
        )

        if effective_override:
            spoken_text = cleaned_event
            cache_tts = True
        else:
            spoken_text = await async_generate_ai_message(
                self.hass,
                self.config,
                cleaned_event,
                chosen_persona,
                timeout_seconds=self.gemini_timeout,
            )
            cache_tts = bool(self.config.get(CONF_CACHE_AI_TTS, DEFAULT_CACHE_AI_TTS))

        await self.async_speak_message_soundbar(
            text_message=spoken_text,
            original_message=cleaned_event,
            sonos_entity_id=sonos_entity_id,
            target_entities=target_entities,
            volume_level=volume_level,
            voice=chosen_persona["voice"],
            gender=chosen_persona["gender"],
            pitch=chosen_persona["pitch"],
            speed=chosen_persona["speed"],
            persona_id=chosen_persona["id"],
            restore_state=restore_state,
            ignore_mute_switch=ignore_mute_switch,
            chime=chime,
            cache_tts=cache_tts,
        )
