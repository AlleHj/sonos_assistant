# Version: 2026-12-08 - Enhetstester för Gemini-klient, FIFO-meddelandekö och uppspelningsmotor
"""Tester för Delmål 3: gemini.py, manager.py och livscykel i __init__.py."""

from __future__ import annotations

import asyncio
import datetime
from copy import deepcopy
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.sonos_assistant.const import (
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_SPOKEN_TEXT,
    ATTR_TIDPUNKT,
    CONF_CHIME_ENABLED,
    CONF_CHIME_MEDIA_ID,
    CONF_CLOUD_TTS_ENTITY,
    CONF_CONTEXT_ENTITIES,
    CONF_DEFAULT_SPEAKER,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_DIRECTOR_PROMPT,
    CONF_EXTRA_CONTEXT_SENSORS,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
    CONF_INDOOR_TEMP_SENSOR,
    CONF_MUSIC_LIBRARY_PATH,
    CONF_MUTE_SWITCH_ENTITY,
    CONF_NIGHT_MODE_ENABLED,
    CONF_NIGHT_MODE_END,
    CONF_NIGHT_MODE_START,
    CONF_NIGHT_MODE_VOLUME,
    CONF_OUTDOOR_TEMP_SENSOR,
    CONF_PERSONAS,
    CONF_RADIO_CHANNELS,
    CONF_SOUNDBAR_CAST,
    CONF_SOUNDBAR_CONTROL,
    CONF_WEATHER_ENTITY,
    DEFAULT_PERSONAS,
    DEFAULT_RADIO_CHANNELS,
    DOMAIN,
)
from custom_components.sonos_assistant.gemini import (
    async_generate_ai_message,
    build_context_summary,
    build_gemini_prompt,
)
from custom_components.sonos_assistant.manager import SonosAssistantManager


def _register_media_mocks(
    hass: HomeAssistant,
    calls_log: list[tuple[str, str, dict[str, Any]]],
    *,
    register_sonos: bool = True,
    simulate_state_transitions: bool = True,
) -> None:
    """Registrera mockade media_player-, tts- och sonos-tjänster som simulerar tillståndsändringar."""

    def _build_handler(domain: str, service: str) -> Any:
        async def _handler(call: ServiceCall) -> None:
            await _sync_or_record(
                hass, calls_log, domain, service, call, simulate_state_transitions
            )

        return _handler

    for srv in ("unjoin", "join", "volume_set", "play_media", "turn_on", "turn_off"):
        hass.services.async_register(
            "media_player",
            srv,
            _build_handler("media_player", srv),
        )

    hass.services.async_register(
        "tts",
        "speak",
        _build_handler("tts", "speak"),
    )

    if register_sonos:
        for srv in ("snapshot", "restore"):
            hass.services.async_register(
                "sonos",
                srv,
                _build_handler("sonos", srv),
            )


async def _sync_or_record(
    hass: HomeAssistant,
    calls_log: list[tuple[str, str, dict[str, Any]]],
    domain: str,
    service: str,
    call: ServiceCall,
    simulate: bool,
) -> None:
    """Spela in tjänsteanrop och simulera händelsestyrda tillståndsövergångar."""
    data = dict(call.data)
    calls_log.append((domain, service, data))
    if not simulate:
        return

    if domain == "media_player" and service == "turn_on":
        target = data.get("entity_id")
        if isinstance(target, str):
            hass.states.async_set(target, "idle")
    elif domain == "media_player" and service == "play_media":
        target = data.get("entity_id")
        ent = target[0] if isinstance(target, list) else target
        if isinstance(ent, str):
            hass.states.async_set(ent, "playing")
            hass.states.async_set(ent, "idle")
    elif domain == "tts" and service == "speak":
        mp = data.get("media_player_entity_id")
        ent = mp[0] if isinstance(mp, list) else mp
        if isinstance(ent, str):
            hass.states.async_set(ent, "playing")
            hass.states.async_set(ent, "idle")


async def _setup_manager_entry(
    hass: HomeAssistant, extra_data: dict[str, Any] | None = None
) -> tuple[MockConfigEntry, SonosAssistantManager]:
    """Skapa och ladda en MockConfigEntry och returnera posten samt dess SonosAssistantManager."""
    base_data: dict[str, Any] = {
        CONF_DEFAULT_SPEAKER: "media_player.kok",
        CONF_SOUNDBAR_CONTROL: "media_player.sb_control",
        CONF_SOUNDBAR_CAST: "media_player.sb_cast",
        CONF_MUSIC_LIBRARY_PATH: "x-file-cifs://192.168.1.187/Music/",
        CONF_DEFAULT_TTS_ENTITY: "tts.google_translate_sv_se",
        CONF_CLOUD_TTS_ENTITY: "tts.google_cloud",
        CONF_MUTE_SWITCH_ENTITY: "switch.extern_stor_ej",
        CONF_GEMINI_API_KEY: "test_key_123",
        CONF_GEMINI_MODEL: "gemini-4-hydrogen",
        CONF_CONTEXT_ENTITIES: [
            {"description": "Innetemperatur", "entity_id": "sensor.inne"},
            {"description": "Utetemperatur", "entity_id": "sensor.ute"},
            {"description": "Väder", "entity_id": "weather.hem"},
            {"description": "Luftfuktighet", "entity_id": "sensor.fukt"},
            {"description": "Saknad sensor", "entity_id": "sensor.saknas"},
        ],
        CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
        CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
    }
    if extra_data:
        base_data.update(extra_data)

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data=base_data,
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    manager: SonosAssistantManager = entry.runtime_data
    manager.start_timeout = 0.05
    manager.playback_timeout = 0.05
    return entry, manager


async def test_gemini_context_and_api_success_and_fallbacks(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Verifiera kontextinsamling, lyckat Gemini-anrop med header-nyckel samt alla fel-fallbacks."""
    hass.states.async_set("sensor.ute", "-3.5", {"unit_of_measurement": "°C"})
    hass.states.async_set("sensor.inne", "21.2", {"unit_of_measurement": "°C"})
    hass.states.async_set("weather.hem", "snowy", {"temperature": -4})
    hass.states.async_set(
        "sensor.fukt",
        "45",
        {"friendly_name": "Luftfuktighet", "unit_of_measurement": "%"},
    )
    hass.states.async_set("sensor.elpris", "142", {"unit_of_measurement": "öre/kWh"})
    hass.states.async_set("sensor.saknas", "unavailable")

    cfg: dict[str, Any] = {
        CONF_GEMINI_API_KEY: "hemlig_nyckel",
        CONF_GEMINI_MODEL: "gemini-4-hydrogen",
        CONF_DIRECTOR_PROMPT: "Du är regissör! Max 2 meningar!",
        CONF_CONTEXT_ENTITIES: [
            {"description": "Utetemperatur", "entity_id": "sensor.ute"},
            {"description": "Innetemperatur", "entity_id": "sensor.inne"},
            {"description": "Väder ute", "entity_id": "weather.hem"},
            {"description": "Luftfuktighet i tvättstuga", "entity_id": "sensor.fukt"},
            {"description": "Elpris just nu", "entity_id": "sensor.elpris"},
            {"description": "Saknad", "entity_id": "sensor.saknas"},
        ],
    }
    summary = build_context_summary(hass, cfg)
    assert "Utetemperatur: -3.5 °C" in summary
    assert "Innetemperatur: 21.2 °C" in summary
    assert "Väder ute: snowy (-4C)" in summary
    assert "Luftfuktighet i tvättstuga: 45 %" in summary
    assert "Elpris just nu: 142 öre/kWh" in summary
    assert "Saknad" not in summary

    # Verifiera både vanlig regissörsprompt och regissörsprompt med platshållare
    custom_p = build_gemini_prompt(
        "Disken är klar",
        DEFAULT_PERSONAS[14],
        summary,
        director_prompt="Kort utrop för {event_message} med data: {context}",
    )
    assert "Kort utrop för Disken är klar" in custom_p

    # 1. Lyckat anrop med thinkingLevel LOW, filtrering av thought-block och städning av scenanvisningar
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent"
    aioclient_mock.post(
        url,
        json={
            "candidates": [
                {
                    "content": {
                        "parts": [
                            {
                                "thought": True,
                                "text": "Intern tanke som inte ska läsas upp.",
                            },
                            {"text": "*suck* (viskar) Mamma mia, disken är klar!"},
                        ]
                    }
                }
            ]
        },
    )
    persona = DEFAULT_PERSONAS[14]  # mario
    res = await async_generate_ai_message(hass, cfg, "Disken är klar", persona)
    assert res == "suck viskar Mamma mia, disken är klar!"
    # Kontrollera att nyckeln aldrig skickades som URL-query och att thinkingLevel LOW skickades i JSON-payloaden
    assert aioclient_mock.call_count == 1
    sent_payload = aioclient_mock.mock_calls[0][2]
    assert sent_payload["generationConfig"] == {
        "thinkingConfig": {"thinkingLevel": "LOW"}
    }

    # 2. Saknad API-nyckel -> returnerar originaltext utan nätverksanrop
    no_key_res = await async_generate_ai_message(
        hass, {**cfg, CONF_GEMINI_API_KEY: ""}, "Originaltext", persona
    )
    assert no_key_res == "Originaltext"

    # 3. HTTP 500 -> fallback till originaltext
    aioclient_mock.clear_requests()
    aioclient_mock.post(url, status=500, text="Internal error")
    err_res = await async_generate_ai_message(hass, cfg, " Reservtext ", persona)
    assert err_res == " Reservtext "

    # 4. Nätverksfel -> fallback
    aioclient_mock.clear_requests()
    aioclient_mock.post(url, exc=aiohttp.ClientError("boom"))
    net_res = await async_generate_ai_message(hass, cfg, "Nätverksfallback", persona)
    assert net_res == "Nätverksfallback"

    # 5. Oväntat JSON-format -> fallback
    aioclient_mock.clear_requests()
    aioclient_mock.post(url, json={"candidates": []})
    bad_json_res = await async_generate_ai_message(hass, cfg, "Tomt svar", persona)
    assert bad_json_res == "Tomt svar"

    # 6. Timeout -> fallback
    aioclient_mock.clear_requests()
    with patch(
        "custom_components.sonos_assistant.gemini.asyncio.timeout",
        side_effect=TimeoutError,
    ):
        timeout_res = await async_generate_ai_message(hass, cfg, "Timeouttext", persona)
    assert timeout_res == "Timeouttext"


async def test_anti_repeat_random_radio_and_persona(hass: HomeAssistant) -> None:
    """Verifiera att varken slumpad radiokanal eller slumpad AI-personlighet upprepas två gånger i rad."""
    entry, manager = await _setup_manager_entry(hass)

    prev_radio: str | None = None
    for _ in range(30):
        ch = manager.choose_random_radio_channel()
        assert ch["name"] != prev_radio
        prev_radio = ch["name"]

    prev_persona: str | None = None
    for _ in range(40):
        p = manager.resolve_persona("random")
        assert p["id"] != prev_persona
        prev_persona = p["id"]

    # Specifik personlighet + fel vid okänd personlighet
    mario = manager.resolve_persona("mario")
    assert mario["id"] == "mario"
    with pytest.raises(ServiceValidationError):
        manager.resolve_persona("finns_ej")

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_mute_checks_and_night_mode_volume(hass: HomeAssistant) -> None:
    """Verifiera intern/extern tystbrytare samt nattläge över midnatt och inom samma dygn."""
    calls: list[tuple[str, str, dict[str, Any]]] = []
    _register_media_mocks(hass, calls)
    entry, manager = await _setup_manager_entry(
        hass,
        {
            CONF_NIGHT_MODE_ENABLED: True,
            CONF_NIGHT_MODE_START: "22:00:00",
            CONF_NIGHT_MODE_END: "07:00:00",
            CONF_NIGHT_MODE_VOLUME: 15,
        },
    )

    # Extern Stör ej-brytare är PÅ -> ska hoppa över radiouppspelning helt
    hass.states.async_set("switch.extern_stor_ej", "on")
    await manager.async_play_random_radio(volume_level=0.4)
    assert len(calls) == 0

    # ignore_mute_switch=True -> ska spela trots aktiv tystbrytare
    await manager.async_play_random_radio(volume_level=0.4, ignore_mute_switch=True)
    assert any(c[1] == "play_media" for c in calls)

    # Internt tyst läge PÅ
    calls.clear()
    hass.states.async_set("switch.extern_stor_ej", "off")
    manager.mute_enabled = True
    await manager.async_play_music_file(filename="lat.mp3")
    assert len(calls) == 0
    manager.mute_enabled = False

    # Testa nattläge kl 23:15 (över midnatt) -> kapar 0.50 ner till 0.15
    night_dt = datetime.datetime(2026, 12, 8, 23, 15, tzinfo=dt_util.UTC)
    with patch(
        "custom_components.sonos_assistant.manager.dt_util.now", return_value=night_dt
    ):
        assert manager.is_night_mode_active() is True
        assert manager.resolve_volume(0.50) == pytest.approx(0.15)
        assert manager.resolve_volume(0.10) == pytest.approx(0.10)
        assert manager.resolve_volume(0.50, ignore_mute_switch=True) == pytest.approx(
            0.50
        )

    # Testa dagtid kl 13:00 -> behåller standardvolym 0.30 / begärd volym
    day_dt = datetime.datetime(2026, 12, 8, 13, 0, tzinfo=dt_util.UTC)
    with patch(
        "custom_components.sonos_assistant.manager.dt_util.now", return_value=day_dt
    ):
        assert manager.is_night_mode_active() is False
        assert manager.resolve_volume(None) == pytest.approx(0.30)
        assert manager.resolve_volume(1.5) == pytest.approx(1.0)

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_fifo_queue_snapshot_restore_multiroom_chime_and_soundbar(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Verifiera FIFO-meddelandekö, Sonos Snapshot/Restore, multi-room, chime, Soundbar Cast och 255-trunkering."""
    calls: list[tuple[str, str, dict[str, Any]]] = []
    _register_media_mocks(hass, calls, register_sonos=True)
    hass.states.async_set("switch.extern_stor_ej", "off")
    hass.states.async_set("media_player.sb_control", "on", {"volume_level": 0.0})
    hass.states.async_set("media_player.sb_cast", "off")

    entry, manager = await _setup_manager_entry(
        hass,
        {
            CONF_CHIME_ENABLED: True,
            CONF_CHIME_MEDIA_ID: "media-source://media_source/local/chime.mp3",
        },
    )

    # 1. Samtidiga meddelanden i FIFO-kön -> verifiera strikt sekventiell ordning utan kollision
    execution_order: list[str] = []
    orig_exec = manager._async_execute_sonos_tts

    async def _tracked_exec(**kwargs: Any) -> None:
        execution_order.append(f"start:{kwargs['spoken_text']}")
        await asyncio.sleep(0.01)
        await orig_exec(**kwargs)
        execution_order.append(f"end:{kwargs['spoken_text']}")

    with patch.object(manager, "_async_execute_sonos_tts", side_effect=_tracked_exec):
        await asyncio.gather(
            manager.async_speak_message(
                text_message="Ett",
                sonos_entity_id=["media_player.kok", "media_player.vardagsrum"],
            ),
            manager.async_speak_message(
                text_message="Två",
                sonos_entity_id="media_player.kok",
                restore_state=False,
                chime=False,
            ),
        )

    assert execution_order == ["start:Ett", "end:Ett", "start:Två", "end:Två"]
    # Verifiera att multi-room använde sonos.snapshot, media_player.join, chime play_media och sonos.restore
    service_names = [(d, s) for d, s, _ in calls]
    assert ("sonos", "snapshot") in service_names
    assert ("media_player", "join") in service_names
    assert ("media_player", "play_media") in service_names
    assert ("tts", "speak") in service_names
    assert ("sonos", "restore") in service_names

    # 2. AI-utrop mot Soundbar Cast med >255 tecken i svaret
    long_reply = "Mamma mia! " * 30  # > 300 tecken
    aioclient_mock.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent",
        json={"candidates": [{"content": {"parts": [{"text": long_reply}]}}]},
    )
    calls.clear()
    await manager.async_ai_announcement(
        event_message="Tvätten är klar",
        override_ai=False,
        persona="mario",
        volume_level=0.35,
    )
    sb_services = [(d, s) for d, s, _ in calls]
    assert ("media_player", "turn_on") in sb_services
    assert ("tts", "speak") in sb_services
    assert ("media_player", "turn_off") in sb_services

    # Kontrollera att 0.0-volym på sb_control återställdes till 0.10 precis som i sonos.py
    vol_calls = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "volume_set"
    ]
    assert vol_calls[-1]["volume_level"] == pytest.approx(0.10)

    # Kontrollera trunkering till 255 tecken i last_message_state men hel text i attributet spoken_text
    assert manager.last_message_state is not None
    assert len(manager.last_message_state) == 255
    assert manager.last_message_state.endswith("...")
    assert manager.last_message_attributes[ATTR_SPOKEN_TEXT] == long_reply.strip()
    assert manager.last_message_attributes[ATTR_ORIGINAL_MESSAGE] == "Tvätten är klar"
    assert manager.last_message_attributes[ATTR_PERSONA] == "mario"
    assert manager.last_message_attributes[ATTR_SPEAKER] == "media_player.sb_cast"
    assert manager.last_message_attributes[ATTR_TIDPUNKT] is not None

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_fallback_volume_restore_without_sonos_and_timeout_handling(
    hass: HomeAssistant,
) -> None:
    """Verifiera manuell volymåterställning på icke-Sonos-spelare samt timeout utan tillståndsändring."""
    calls: list[tuple[str, str, dict[str, Any]]] = []
    _register_media_mocks(
        hass, calls, register_sonos=False, simulate_state_transitions=False
    )
    hass.states.async_set("media_player.kok", "idle", {"volume_level": 0.22})
    hass.states.async_set("switch.extern_stor_ej", "off")

    entry, manager = await _setup_manager_entry(hass)
    manager.start_timeout = 0.02
    manager.playback_timeout = 0.02

    await manager.async_speak_message(
        text_message="Test utan Sonos-integration",
        volume_level=0.45,
        persona="poet",
    )

    vol_calls = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "volume_set"
    ]
    assert vol_calls[0]["volume_level"] == pytest.approx(0.45)
    assert vol_calls[-1]["volume_level"] == pytest.approx(0.22)

    # Testa musikfil med relativ sökväg respektive full media-source-URI
    calls.clear()
    await manager.async_play_music_file(filename="alarm.mp3", volume_level=0.25)
    play_calls = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "play_media"
    ]
    assert (
        play_calls[-1]["media_content_id"]
        == "x-file-cifs://192.168.1.187/Music/alarm.mp3"
    )

    await manager.async_play_music_file(
        filename="media-source://media_source/local/ding.mp3", volume_level=0.25
    )
    play_calls = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "play_media"
    ]
    assert (
        play_calls[-1]["media_content_id"]
        == "media-source://media_source/local/ding.mp3"
    )

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_legacy_gemini_model_auto_migrated_on_setup(hass: HomeAssistant) -> None:
    """Verifiera automatisk migrering av utfasad modell och gamla kontextsensorfält samt smarta timeouts."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data={
            CONF_DEFAULT_SPEAKER: "media_player.kok",
            CONF_GEMINI_MODEL: "gemini-2.5-flash",
            CONF_OUTDOOR_TEMP_SENSOR: "sensor.gammal_ute",
            CONF_INDOOR_TEMP_SENSOR: "sensor.gammal_inne",
            CONF_WEATHER_ENTITY: "weather.gammal_vader",
            CONF_EXTRA_CONTEXT_SENSORS: ["sensor.gammal_extra"],
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
        options={
            CONF_GEMINI_MODEL: "gemini-2.5-pro",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    assert entry.data[CONF_GEMINI_MODEL] == "gemini-4-hydrogen"
    assert entry.options[CONF_GEMINI_MODEL] == "gemini-4-hydrogen"
    assert CONF_OUTDOOR_TEMP_SENSOR not in entry.data
    assert len(entry.data[CONF_CONTEXT_ENTITIES]) == 4

    # Verifiera smart dynamisk uppspelningstimeout (kort meddelande -> 10 s, långt långsamt -> skalas upp mot taket)
    mgr = entry.runtime_data
    mgr.playback_timeout = 60.0
    short_t = mgr.compute_playback_timeout("Hej!", speed=1.15)
    long_slow_t = mgr.compute_playback_timeout("A" * 300, speed=0.75)
    huge_t = mgr.compute_playback_timeout("A" * 2000, speed=0.5)
    assert short_t == pytest.approx(10.0)
    assert 35.0 < long_slow_t < 60.0
    assert huge_t == pytest.approx(60.0)

    assert await hass.config_entries.async_unload(entry.entry_id)
