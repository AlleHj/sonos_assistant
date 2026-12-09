# Version: 2026-12-08 - Uppdelat ConfigFlow och OptionsFlow med visuella listor, regissörsprompt och smarta timeouts
"""Konfigurationsflöde och inställningsflöde för Sonos Assistant."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

import probatio as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_CACHE_AI_TTS,
    CONF_CHIME_ENABLED,
    CONF_CHIME_MEDIA_ID,
    CONF_CHIME_MEDIA_TYPE,
    CONF_CLOUD_TTS_ENTITY,
    CONF_CONTEXT_ENTITIES,
    CONF_DEFAULT_SPEAKER,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_DIRECTOR_PROMPT,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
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
    DEFAULT_DIRECTOR_PROMPT,
    DEFAULT_GEMINI_MODEL,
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
    DOMAIN,
    GEMINI_MODEL_OPTIONS,
    PERSONA_RANDOM_ALIASES,
    ContextEntityDict,
    PersonaDict,
    RadioChannelDict,
)

CONF_CONFIGURE_ADVANCED = "configure_advanced"
CONF_RESET_DEFAULTS = "reset_defaults"
CONF_RESET_DIRECTOR_PROMPT = "reset_director_prompt"

# Fält som representerar valfria enskilda entitetsväljare
_OPTIONAL_ENTITY_KEYS: tuple[str, ...] = (
    CONF_DEFAULT_SPEAKER,
    CONF_SOUNDBAR_CONTROL,
    CONF_SOUNDBAR_CAST,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_CLOUD_TTS_ENTITY,
    CONF_MUTE_SWITCH_ENTITY,
)


def _filter_suggested_values(
    current: Mapping[str, Any], keys: tuple[str, ...]
) -> dict[str, Any]:
    """Bygg förslagsvärden för ett formulär och utelämna tomma entitetssträngar."""
    suggested: dict[str, Any] = {}
    for key in keys:
        val = current.get(key)
        if key in _OPTIONAL_ENTITY_KEYS:
            if isinstance(val, str) and val.strip():
                suggested[key] = val.strip()
        elif key == CONF_GEMINI_MODEL:
            suggested[key] = (
                val if val in GEMINI_MODEL_OPTIONS else DEFAULT_GEMINI_MODEL
            )
        elif val is not None:
            suggested[key] = val
    return suggested


def _normalize_basic_input(
    user_input: Mapping[str, Any],
    managed_keys: tuple[str, ...],
) -> dict[str, Any]:
    """Normalisera inskickade grundfält så att rensade valfria fält sparas som None/tomma."""
    normalized: dict[str, Any] = {}
    for key in managed_keys:
        if key in _OPTIONAL_ENTITY_KEYS:
            raw = user_input.get(key)
            normalized[key] = (
                raw.strip() if isinstance(raw, str) and raw.strip() else None
            )
        elif key == CONF_GEMINI_API_KEY:
            raw_key = user_input.get(key, "")
            normalized[key] = str(raw_key).strip() if raw_key is not None else ""
        elif key == CONF_MUSIC_LIBRARY_PATH:
            raw_path = str(user_input.get(key, DEFAULT_MUSIC_LIBRARY_PATH)).strip()
            normalized[key] = raw_path or DEFAULT_MUSIC_LIBRARY_PATH
        elif key == CONF_GEMINI_MODEL:
            raw_model = str(user_input.get(key, DEFAULT_GEMINI_MODEL)).strip()
            normalized[key] = (
                raw_model if raw_model in GEMINI_MODEL_OPTIONS else DEFAULT_GEMINI_MODEL
            )
        elif key in user_input:
            normalized[key] = user_input[key]
    return normalized


def _build_radio_channels_selector() -> selector.ObjectSelector:
    """Skapa visuell listväljare för radiokanaler (lägg till, redigera och ta bort i lista)."""
    return selector.ObjectSelector(
        selector.ObjectSelectorConfig(
            multiple=True,
            label_field="name",
            description_field="media_content_id",
            translation_key=CONF_RADIO_CHANNELS,
            fields={
                "name": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.TextSelector(),
                ),
                "media_content_type": selector.ObjectSelectorField(
                    required=True,
                    default="music",
                    selector=selector.TextSelector(),
                ),
                "media_content_id": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.TextSelector(),
                ),
            },
        )
    )


def _build_personas_selector() -> selector.ObjectSelector:
    """Skapa visuell listväljare för alla AI-karaktärer (skapa egna, redigera och ta bort i lista)."""
    return selector.ObjectSelector(
        selector.ObjectSelectorConfig(
            multiple=True,
            label_field="id",
            description_field="voice",
            translation_key=CONF_PERSONAS,
            fields={
                "id": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.TextSelector(),
                ),
                "voice": selector.ObjectSelectorField(
                    required=True,
                    default="sv-SE-Wavenet-A",
                    selector=selector.TextSelector(),
                ),
                "gender": selector.ObjectSelectorField(
                    required=True,
                    default="female",
                    selector=selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=["female", "male", "neutral"],
                            custom_value=True,
                            mode=selector.SelectSelectorMode.DROPDOWN,
                        )
                    ),
                ),
                "pitch": selector.ObjectSelectorField(
                    required=True,
                    default=0.0,
                    selector=selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=-20.0,
                            max=20.0,
                            step=0.5,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                ),
                "speed": selector.ObjectSelectorField(
                    required=True,
                    default=1.0,
                    selector=selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0.25,
                            max=4.0,
                            step=0.05,
                            mode=selector.NumberSelectorMode.BOX,
                        )
                    ),
                ),
                "instruction": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.TextSelector(
                        selector.TextSelectorConfig(multiline=True)
                    ),
                ),
            },
        )
    )


def _build_context_entities_selector() -> selector.ObjectSelector:
    """Skapa visuell listväljare för kontext-entiteter med egen beskrivning och entitet."""
    return selector.ObjectSelector(
        selector.ObjectSelectorConfig(
            multiple=True,
            label_field="description",
            description_field="entity_id",
            translation_key=CONF_CONTEXT_ENTITIES,
            fields={
                "description": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.TextSelector(),
                ),
                "entity_id": selector.ObjectSelectorField(
                    required=True,
                    selector=selector.EntitySelector(selector.EntitySelectorConfig()),
                ),
            },
        )
    )


def _validate_radio_channels_list(
    raw_channels: Any,
) -> tuple[list[RadioChannelDict], str | None]:
    """Validera en lista med radiokanaler från UI-listväljaren."""
    if not isinstance(raw_channels, list) or not raw_channels:
        return ([], "cannot_remove_last")

    validated: list[RadioChannelDict] = []
    seen_names: set[str] = set()

    for item in raw_channels:
        if not isinstance(item, Mapping):
            return ([], "invalid_name")
        name = str(item.get("name", "")).strip()
        content_type = str(item.get("media_content_type", "music")).strip() or "music"
        content_id = str(item.get("media_content_id", "")).strip()

        if not name:
            return ([], "invalid_name")
        if not content_id:
            return ([], "invalid_media_id")
        lower_name = name.lower()
        if lower_name in seen_names:
            return ([], "duplicate_item")
        seen_names.add(lower_name)
        validated.append(
            {
                "name": name,
                "media_content_type": content_type,
                "media_content_id": content_id,
            }
        )

    return (validated, None)


def _validate_personas_list(
    raw_personas: Any,
) -> tuple[list[PersonaDict], str | None]:
    """Validera en lista med AI-karaktärer från UI-listväljaren."""
    if not isinstance(raw_personas, list) or not raw_personas:
        return ([], "cannot_remove_last")

    validated: list[PersonaDict] = []
    seen_ids: set[str] = set()

    for item in raw_personas:
        if not isinstance(item, Mapping):
            return ([], "invalid_persona_id")
        persona_id = str(item.get("id", "")).strip()
        instruction = str(item.get("instruction", "")).strip()

        if not persona_id or persona_id.lower() in PERSONA_RANDOM_ALIASES:
            return ([], "invalid_persona_id")
        if not instruction:
            return ([], "invalid_instruction")
        lower_id = persona_id.lower()
        if lower_id in seen_ids:
            return ([], "duplicate_item")
        seen_ids.add(lower_id)

        voice = str(item.get("voice", "sv-SE-Wavenet-A")).strip() or "sv-SE-Wavenet-A"
        gender = str(item.get("gender", "female")).strip() or "female"
        pitch = float(item.get("pitch", 0.0))
        speed = float(item.get("speed", 1.0))

        validated.append(
            {
                "id": persona_id,
                "voice": voice,
                "gender": gender,
                "pitch": pitch,
                "speed": speed,
                "instruction": instruction,
            }
        )

    return (validated, None)


def _validate_context_entities_list(
    raw_items: Any,
) -> tuple[list[ContextEntityDict], str | None]:
    """Validera användarens lista med kontext-entiteter och beskrivningar (kan vara tom)."""
    if raw_items is None or raw_items == []:
        return ([], None)
    if not isinstance(raw_items, list):
        return ([], "invalid_context_item")

    validated: list[ContextEntityDict] = []
    for item in raw_items:
        if not isinstance(item, Mapping):
            return ([], "invalid_context_item")
        desc = str(item.get("description", "")).strip()
        ent_id = str(item.get("entity_id", "")).strip()
        if not desc or not ent_id or "." not in ent_id:
            return ([], "invalid_context_item")
        validated.append({"description": desc, "entity_id": ent_id})

    return (validated, None)


def _build_general_schema_dict() -> dict[Any, Any]:
    """Skapa schemafält för högtalare, musikbibliotek, TTS och extern Stör ej-brytare."""
    return {
        vol.Optional(CONF_DEFAULT_SPEAKER): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="media_player")
        ),
        vol.Optional(CONF_SOUNDBAR_CONTROL): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="media_player")
        ),
        vol.Optional(CONF_SOUNDBAR_CAST): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="media_player")
        ),
        vol.Required(
            CONF_MUSIC_LIBRARY_PATH, default=DEFAULT_MUSIC_LIBRARY_PATH
        ): selector.TextSelector(),
        vol.Optional(CONF_DEFAULT_TTS_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="tts")
        ),
        vol.Optional(CONF_CLOUD_TTS_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="tts")
        ),
        vol.Optional(CONF_MUTE_SWITCH_ENTITY): selector.EntitySelector(
            selector.EntitySelectorConfig(
                domain=["switch", "input_boolean", "binary_sensor"]
            )
        ),
    }


def _build_basic_gemini_schema_dict() -> dict[Any, Any]:
    """Skapa de två grundläggande fälten för Gemini API-nyckel och modell på startsidan."""
    return {
        vol.Optional(CONF_GEMINI_API_KEY, default=""): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
        ),
        vol.Required(
            CONF_GEMINI_MODEL, default=DEFAULT_GEMINI_MODEL
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=GEMINI_MODEL_OPTIONS,
                custom_value=False,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        ),
    }


def _build_ai_context_schema_dict(*, include_api_fields: bool) -> dict[Any, Any]:
    """Skapa schemafält för regissörsprompt och dynamisk lista med kontext-entiteter."""
    fields: dict[Any, Any] = {}
    if include_api_fields:
        fields.update(_build_basic_gemini_schema_dict())

    fields.update(
        {
            vol.Required(
                CONF_DIRECTOR_PROMPT, default=DEFAULT_DIRECTOR_PROMPT
            ): selector.TextSelector(selector.TextSelectorConfig(multiline=True)),
            vol.Optional(
                CONF_RESET_DIRECTOR_PROMPT, default=False
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_CONTEXT_ENTITIES, default=[]
            ): _build_context_entities_selector(),
        }
    )
    return fields


def _build_playback_and_timeouts_schema_dict() -> dict[Any, Any]:
    """Skapa schemafält för försignal, nattläge, smarta tidsgränser och AI-TTS-cache."""
    return {
        vol.Required(
            CONF_CHIME_ENABLED, default=DEFAULT_CHIME_ENABLED
        ): selector.BooleanSelector(),
        vol.Optional(CONF_CHIME_MEDIA_ID, default=""): selector.TextSelector(),
        vol.Required(
            CONF_CHIME_MEDIA_TYPE, default=DEFAULT_CHIME_MEDIA_TYPE
        ): selector.TextSelector(),
        vol.Required(
            CONF_NIGHT_MODE_ENABLED, default=DEFAULT_NIGHT_MODE_ENABLED
        ): selector.BooleanSelector(),
        vol.Required(
            CONF_NIGHT_MODE_START, default=DEFAULT_NIGHT_MODE_START
        ): selector.TimeSelector(),
        vol.Required(
            CONF_NIGHT_MODE_END, default=DEFAULT_NIGHT_MODE_END
        ): selector.TimeSelector(),
        vol.Required(
            CONF_NIGHT_MODE_VOLUME, default=DEFAULT_NIGHT_MODE_VOLUME
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0,
                max=100,
                step=1,
                unit_of_measurement="%",
                mode=selector.NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(
            CONF_GEMINI_TIMEOUT, default=int(DEFAULT_GEMINI_TIMEOUT)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=3,
                max=30,
                step=1,
                unit_of_measurement="s",
                mode=selector.NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(
            CONF_START_TIMEOUT, default=int(DEFAULT_START_TIMEOUT)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=2,
                max=20,
                step=1,
                unit_of_measurement="s",
                mode=selector.NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(
            CONF_PLAYBACK_TIMEOUT, default=int(DEFAULT_PLAYBACK_TIMEOUT)
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=15,
                max=180,
                step=5,
                unit_of_measurement="s",
                mode=selector.NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(
            CONF_CACHE_AI_TTS, default=DEFAULT_CACHE_AI_TTS
        ): selector.BooleanSelector(),
    }


def _extract_playback_updates(user_input: Mapping[str, Any]) -> dict[str, Any]:
    """Extrahera och typkonvertera inställningar för försignal, nattläge och smarta timeouts."""
    return {
        CONF_CHIME_ENABLED: bool(
            user_input.get(CONF_CHIME_ENABLED, DEFAULT_CHIME_ENABLED)
        ),
        CONF_CHIME_MEDIA_ID: str(user_input.get(CONF_CHIME_MEDIA_ID, "")).strip(),
        CONF_CHIME_MEDIA_TYPE: (
            str(user_input.get(CONF_CHIME_MEDIA_TYPE, DEFAULT_CHIME_MEDIA_TYPE)).strip()
            or DEFAULT_CHIME_MEDIA_TYPE
        ),
        CONF_NIGHT_MODE_ENABLED: bool(
            user_input.get(CONF_NIGHT_MODE_ENABLED, DEFAULT_NIGHT_MODE_ENABLED)
        ),
        CONF_NIGHT_MODE_START: str(
            user_input.get(CONF_NIGHT_MODE_START, DEFAULT_NIGHT_MODE_START)
        ),
        CONF_NIGHT_MODE_END: str(
            user_input.get(CONF_NIGHT_MODE_END, DEFAULT_NIGHT_MODE_END)
        ),
        CONF_NIGHT_MODE_VOLUME: round(
            float(user_input.get(CONF_NIGHT_MODE_VOLUME, DEFAULT_NIGHT_MODE_VOLUME))
        ),
        CONF_GEMINI_TIMEOUT: float(
            user_input.get(CONF_GEMINI_TIMEOUT, DEFAULT_GEMINI_TIMEOUT)
        ),
        CONF_START_TIMEOUT: float(
            user_input.get(CONF_START_TIMEOUT, DEFAULT_START_TIMEOUT)
        ),
        CONF_PLAYBACK_TIMEOUT: float(
            user_input.get(CONF_PLAYBACK_TIMEOUT, DEFAULT_PLAYBACK_TIMEOUT)
        ),
        CONF_CACHE_AI_TTS: bool(
            user_input.get(CONF_CACHE_AI_TTS, DEFAULT_CACHE_AI_TTS)
        ),
    }


class SonosAssistantConfigFlow(ConfigFlow, domain=DOMAIN):
    """Hanterar ett rent grundflöde (Sida 1) med valfri fördjupningsmeny (Sida 2) vid installation."""

    VERSION = 1

    def __init__(self) -> None:
        """Initiera utkastdata för flerstegsinstallation."""
        super().__init__()
        self._draft_data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Returnera OptionsFlow-instansen för Sonos Assistant."""
        _ = config_entry
        return SonosAssistantOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visa den rena grundsidan vid nyinstallation (med valfri genväg till fördjupade sidor)."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        managed_keys = (
            CONF_DEFAULT_SPEAKER,
            CONF_SOUNDBAR_CONTROL,
            CONF_SOUNDBAR_CAST,
            CONF_MUSIC_LIBRARY_PATH,
            CONF_DEFAULT_TTS_ENTITY,
            CONF_CLOUD_TTS_ENTITY,
            CONF_MUTE_SWITCH_ENTITY,
            CONF_GEMINI_API_KEY,
            CONF_GEMINI_MODEL,
        )

        if user_input is not None:
            data = _normalize_basic_input(user_input, managed_keys)
            data[CONF_DIRECTOR_PROMPT] = DEFAULT_DIRECTOR_PROMPT
            data[CONF_CONTEXT_ENTITIES] = []
            data[CONF_CHIME_ENABLED] = DEFAULT_CHIME_ENABLED
            data[CONF_CHIME_MEDIA_ID] = ""
            data[CONF_CHIME_MEDIA_TYPE] = DEFAULT_CHIME_MEDIA_TYPE
            data[CONF_NIGHT_MODE_ENABLED] = DEFAULT_NIGHT_MODE_ENABLED
            data[CONF_NIGHT_MODE_START] = DEFAULT_NIGHT_MODE_START
            data[CONF_NIGHT_MODE_END] = DEFAULT_NIGHT_MODE_END
            data[CONF_NIGHT_MODE_VOLUME] = DEFAULT_NIGHT_MODE_VOLUME
            data[CONF_GEMINI_TIMEOUT] = DEFAULT_GEMINI_TIMEOUT
            data[CONF_START_TIMEOUT] = DEFAULT_START_TIMEOUT
            data[CONF_PLAYBACK_TIMEOUT] = DEFAULT_PLAYBACK_TIMEOUT
            data[CONF_CACHE_AI_TTS] = DEFAULT_CACHE_AI_TTS
            data[CONF_RADIO_CHANNELS] = deepcopy(DEFAULT_RADIO_CHANNELS)
            data[CONF_PERSONAS] = deepcopy(DEFAULT_PERSONAS)

            self._draft_data = data
            if bool(user_input.get(CONF_CONFIGURE_ADVANCED, False)):
                return await self.async_step_setup_menu()

            return self.async_create_entry(title="Sonos Assistant", data=data)

        schema = vol.Schema(
            {
                **_build_general_schema_dict(),
                **_build_basic_gemini_schema_dict(),
                vol.Optional(
                    CONF_CONFIGURE_ADVANCED, default=False
                ): selector.BooleanSelector(),
            }
        )
        initial_suggestions: dict[str, Any] = {
            CONF_MUSIC_LIBRARY_PATH: DEFAULT_MUSIC_LIBRARY_PATH,
            CONF_DEFAULT_TTS_ENTITY: DEFAULT_TTS_ENTITY,
            CONF_CLOUD_TTS_ENTITY: DEFAULT_CLOUD_TTS_ENTITY,
            CONF_GEMINI_MODEL: DEFAULT_GEMINI_MODEL,
            CONF_CONFIGURE_ADVANCED: False,
        }
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                schema, initial_suggestions
            ),
        )

    async def async_step_setup_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visa fördjupningsmenyn under installationen så att varje kategori ligger på en egen ren sida."""
        _ = user_input
        return self.async_show_menu(
            step_id="setup_menu",
            menu_options=[
                "setup_ai_context",
                "setup_radio_list",
                "setup_persona_list",
                "setup_playback",
                "setup_finish",
            ],
        )

    async def async_step_setup_ai_context(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Konfigurera regissörsprompt och kontext-entiteter under pågående installation."""
        errors: dict[str, str] = {}
        if user_input is not None:
            ctx_list, err_key = _validate_context_entities_list(
                user_input.get(CONF_CONTEXT_ENTITIES, [])
            )
            if err_key is not None:
                errors[CONF_CONTEXT_ENTITIES] = err_key
            else:
                if bool(user_input.get(CONF_RESET_DIRECTOR_PROMPT, False)):
                    self._draft_data[CONF_DIRECTOR_PROMPT] = DEFAULT_DIRECTOR_PROMPT
                else:
                    prompt_val = str(user_input.get(CONF_DIRECTOR_PROMPT, "")).strip()
                    self._draft_data[CONF_DIRECTOR_PROMPT] = (
                        prompt_val or DEFAULT_DIRECTOR_PROMPT
                    )
                self._draft_data[CONF_CONTEXT_ENTITIES] = ctx_list
                return await self.async_step_setup_menu()

        schema = vol.Schema(_build_ai_context_schema_dict(include_api_fields=False))
        suggested = (
            user_input
            if user_input is not None
            else {
                CONF_DIRECTOR_PROMPT: self._draft_data.get(
                    CONF_DIRECTOR_PROMPT, DEFAULT_DIRECTOR_PROMPT
                ),
                CONF_RESET_DIRECTOR_PROMPT: False,
                CONF_CONTEXT_ENTITIES: deepcopy(
                    self._draft_data.get(CONF_CONTEXT_ENTITIES, [])
                ),
            }
        )
        return self.async_show_form(
            step_id="setup_ai_context",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_setup_radio_list(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Hantera förvalda radiokanaler i visuell lista under pågående installation."""
        errors: dict[str, str] = {}
        current = deepcopy(
            self._draft_data.get(CONF_RADIO_CHANNELS, DEFAULT_RADIO_CHANNELS)
        )
        if user_input is not None:
            if bool(user_input.get(CONF_RESET_DEFAULTS, False)):
                self._draft_data[CONF_RADIO_CHANNELS] = deepcopy(DEFAULT_RADIO_CHANNELS)
                return await self.async_step_setup_menu()

            validated, err_key = _validate_radio_channels_list(
                user_input.get(CONF_RADIO_CHANNELS, [])
            )
            if err_key is not None:
                errors[CONF_RADIO_CHANNELS] = err_key
            else:
                self._draft_data[CONF_RADIO_CHANNELS] = validated
                return await self.async_step_setup_menu()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_RADIO_CHANNELS, default=current
                ): _build_radio_channels_selector(),
                vol.Optional(
                    CONF_RESET_DEFAULTS, default=False
                ): selector.BooleanSelector(),
            }
        )
        suggested = (
            user_input
            if user_input is not None
            else {
                CONF_RADIO_CHANNELS: current,
                CONF_RESET_DEFAULTS: False,
            }
        )
        return self.async_show_form(
            step_id="setup_radio_list",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_setup_persona_list(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Hantera samtliga 16 förvalda AI-karaktärer i visuell lista under pågående installation."""
        errors: dict[str, str] = {}
        current = deepcopy(self._draft_data.get(CONF_PERSONAS, DEFAULT_PERSONAS))
        if user_input is not None:
            if bool(user_input.get(CONF_RESET_DEFAULTS, False)):
                self._draft_data[CONF_PERSONAS] = deepcopy(DEFAULT_PERSONAS)
                return await self.async_step_setup_menu()

            validated, err_key = _validate_personas_list(
                user_input.get(CONF_PERSONAS, [])
            )
            if err_key is not None:
                errors[CONF_PERSONAS] = err_key
            else:
                self._draft_data[CONF_PERSONAS] = validated
                return await self.async_step_setup_menu()

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PERSONAS, default=current
                ): _build_personas_selector(),
                vol.Optional(
                    CONF_RESET_DEFAULTS, default=False
                ): selector.BooleanSelector(),
            }
        )
        suggested = (
            user_input
            if user_input is not None
            else {
                CONF_PERSONAS: current,
                CONF_RESET_DEFAULTS: False,
            }
        )
        return self.async_show_form(
            step_id="setup_persona_list",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_setup_playback(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Konfigurera försignal, nattläge och smarta timeouts under pågående installation."""
        if user_input is not None:
            self._draft_data.update(_extract_playback_updates(user_input))
            return await self.async_step_setup_menu()

        keys = (
            CONF_CHIME_ENABLED,
            CONF_CHIME_MEDIA_ID,
            CONF_CHIME_MEDIA_TYPE,
            CONF_NIGHT_MODE_ENABLED,
            CONF_NIGHT_MODE_START,
            CONF_NIGHT_MODE_END,
            CONF_NIGHT_MODE_VOLUME,
            CONF_GEMINI_TIMEOUT,
            CONF_START_TIMEOUT,
            CONF_PLAYBACK_TIMEOUT,
            CONF_CACHE_AI_TTS,
        )
        schema = vol.Schema(_build_playback_and_timeouts_schema_dict())
        suggested = _filter_suggested_values(self._draft_data, keys)
        return self.async_show_form(
            step_id="setup_playback",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )

    async def async_step_setup_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Slutför flerstegsinstallationen och spara konfigurationsposten."""
        _ = user_input
        return self.async_create_entry(
            title="Sonos Assistant",
            data=self._draft_data,
        )


class SonosAssistantOptionsFlow(OptionsFlowWithReload):
    """Hanterar OptionsFlow uppdelat i 5 rena och överskådliga undersidor."""

    def _get_merged(self) -> dict[str, Any]:
        """Returnera sammanslagen konfiguration (data + options)."""
        merged = dict(self.config_entry.data) | dict(self.config_entry.options)
        merged.setdefault(CONF_RADIO_CHANNELS, deepcopy(DEFAULT_RADIO_CHANNELS))
        merged.setdefault(CONF_PERSONAS, deepcopy(DEFAULT_PERSONAS))
        merged.setdefault(CONF_DIRECTOR_PROMPT, DEFAULT_DIRECTOR_PROMPT)
        merged.setdefault(CONF_CONTEXT_ENTITIES, [])
        return merged

    def _get_channels(self) -> list[RadioChannelDict]:
        """Returnera en djupkopia av konfigurerade radiokanaler."""
        raw = self._get_merged().get(CONF_RADIO_CHANNELS, DEFAULT_RADIO_CHANNELS)
        return deepcopy(list(raw))

    def _get_personas(self) -> list[PersonaDict]:
        """Returnera en djupkopia av konfigurerade AI-karaktärer."""
        raw = self._get_merged().get(CONF_PERSONAS, DEFAULT_PERSONAS)
        return deepcopy(list(raw))

    def _get_context_entities(self) -> list[ContextEntityDict]:
        """Returnera en djupkopia av konfigurerade kontext-entiteter."""
        raw = self._get_merged().get(CONF_CONTEXT_ENTITIES, [])
        return deepcopy(list(raw)) if isinstance(raw, list) else []

    def _save_updates(self, updates: Mapping[str, Any]) -> ConfigFlowResult:
        """Spara uppdaterade alternativ i entry.options och ladda om integrationen automatiskt."""
        new_options = dict(self.config_entry.options) | dict(updates)
        return self.async_create_entry(data=new_options)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Visa den rena huvudmenyn med 5 tydliga undersidor i OptionsFlow."""
        _ = user_input
        return self.async_show_menu(
            step_id="init",
            menu_options=[
                "general",
                "ai_context",
                "radio_list",
                "persona_list",
                "playback",
            ],
        )

    async def async_step_general(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sida 1: Högtalare, Soundbar-par, musikbibliotek, TTS och extern Stör ej-brytare."""
        keys = (
            CONF_DEFAULT_SPEAKER,
            CONF_SOUNDBAR_CONTROL,
            CONF_SOUNDBAR_CAST,
            CONF_MUSIC_LIBRARY_PATH,
            CONF_DEFAULT_TTS_ENTITY,
            CONF_CLOUD_TTS_ENTITY,
            CONF_MUTE_SWITCH_ENTITY,
        )
        if user_input is not None:
            return self._save_updates(_normalize_basic_input(user_input, keys))

        schema = vol.Schema(_build_general_schema_dict())
        suggested = _filter_suggested_values(self._get_merged(), keys)
        return self.async_show_form(
            step_id="general",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )

    async def async_step_ai_context(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sida 2: Gemini API, redigerbar Regissörsprompt och dynamisk lista med Kontext-entiteter."""
        errors: dict[str, str] = {}
        merged = self._get_merged()

        if user_input is not None:
            ctx_list, err_key = _validate_context_entities_list(
                user_input.get(CONF_CONTEXT_ENTITIES, [])
            )
            if err_key is not None:
                errors[CONF_CONTEXT_ENTITIES] = err_key
            else:
                basic_updates = _normalize_basic_input(
                    user_input, (CONF_GEMINI_API_KEY, CONF_GEMINI_MODEL)
                )
                if bool(user_input.get(CONF_RESET_DIRECTOR_PROMPT, False)):
                    director_val = DEFAULT_DIRECTOR_PROMPT
                else:
                    raw_dir = str(user_input.get(CONF_DIRECTOR_PROMPT, "")).strip()
                    director_val = raw_dir or DEFAULT_DIRECTOR_PROMPT

                return self._save_updates(
                    {
                        **basic_updates,
                        CONF_DIRECTOR_PROMPT: director_val,
                        CONF_CONTEXT_ENTITIES: ctx_list,
                    }
                )

        schema = vol.Schema(_build_ai_context_schema_dict(include_api_fields=True))
        if user_input is not None:
            suggested: dict[str, Any] = dict(user_input)
        else:
            suggested = _filter_suggested_values(
                merged, (CONF_GEMINI_API_KEY, CONF_GEMINI_MODEL)
            )
            suggested[CONF_DIRECTOR_PROMPT] = str(
                merged.get(CONF_DIRECTOR_PROMPT) or DEFAULT_DIRECTOR_PROMPT
            )
            suggested[CONF_RESET_DIRECTOR_PROMPT] = False
            suggested[CONF_CONTEXT_ENTITIES] = self._get_context_entities()

        return self.async_show_form(
            step_id="ai_context",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_radio_list(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sida 3: Visuell lista med alla aktiva radiokanaler (ta bort, redigera, lägg till eller återställ)."""
        errors: dict[str, str] = {}
        current_channels = self._get_channels()

        if user_input is not None:
            if bool(user_input.get(CONF_RESET_DEFAULTS, False)):
                return self._save_updates(
                    {CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS)}
                )

            raw_channels = user_input.get(CONF_RADIO_CHANNELS, [])
            validated_channels, err_key = _validate_radio_channels_list(raw_channels)
            if err_key is not None:
                errors[CONF_RADIO_CHANNELS] = err_key
            else:
                return self._save_updates({CONF_RADIO_CHANNELS: validated_channels})

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_RADIO_CHANNELS, default=current_channels
                ): _build_radio_channels_selector(),
                vol.Optional(
                    CONF_RESET_DEFAULTS, default=False
                ): selector.BooleanSelector(),
            }
        )
        suggested = (
            user_input
            if user_input is not None
            else {
                CONF_RADIO_CHANNELS: current_channels,
                CONF_RESET_DEFAULTS: False,
            }
        )
        return self.async_show_form(
            step_id="radio_list",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_persona_list(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sida 4: Visuell lista med alla AI-karaktärer (skapa egna, redigera, ta bort eller återställ)."""
        errors: dict[str, str] = {}
        current_personas = self._get_personas()

        if user_input is not None:
            if bool(user_input.get(CONF_RESET_DEFAULTS, False)):
                return self._save_updates({CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS)})

            raw_personas = user_input.get(CONF_PERSONAS, [])
            validated_personas, err_key = _validate_personas_list(raw_personas)
            if err_key is not None:
                errors[CONF_PERSONAS] = err_key
            else:
                return self._save_updates({CONF_PERSONAS: validated_personas})

        schema = vol.Schema(
            {
                vol.Required(
                    CONF_PERSONAS, default=current_personas
                ): _build_personas_selector(),
                vol.Optional(
                    CONF_RESET_DEFAULTS, default=False
                ): selector.BooleanSelector(),
            }
        )
        suggested = (
            user_input
            if user_input is not None
            else {
                CONF_PERSONAS: current_personas,
                CONF_RESET_DEFAULTS: False,
            }
        )
        return self.async_show_form(
            step_id="persona_list",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
            errors=errors,
        )

    async def async_step_playback(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sida 5: Försignal (chime), tidsstyrt nattläge, smarta tidsgränser och AI-TTS-cache."""
        keys = (
            CONF_CHIME_ENABLED,
            CONF_CHIME_MEDIA_ID,
            CONF_CHIME_MEDIA_TYPE,
            CONF_NIGHT_MODE_ENABLED,
            CONF_NIGHT_MODE_START,
            CONF_NIGHT_MODE_END,
            CONF_NIGHT_MODE_VOLUME,
            CONF_GEMINI_TIMEOUT,
            CONF_START_TIMEOUT,
            CONF_PLAYBACK_TIMEOUT,
            CONF_CACHE_AI_TTS,
        )
        if user_input is not None:
            return self._save_updates(_extract_playback_updates(user_input))

        schema = vol.Schema(_build_playback_and_timeouts_schema_dict())
        suggested = _filter_suggested_values(self._get_merged(), keys)
        return self.async_show_form(
            step_id="playback",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )
