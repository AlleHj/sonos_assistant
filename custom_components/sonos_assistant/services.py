# Version: 2026-12-08 - Registrering, schemavalidering och avregistrering av alla 5 tjänster
"""Tjänstehanterare för Sonos Assistants fem ljud- och AI-tjänster."""

from __future__ import annotations

from typing import Any

import probatio as vol
from homeassistant.const import ATTR_AREA_ID, ATTR_DEVICE_ID, ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er

from .const import (
    DOMAIN,
    SERVICE_AI_ANNOUNCEMENT,
    SERVICE_PLAY_MUSIC_FILE,
    SERVICE_PLAY_RANDOM_RADIO,
    SERVICE_SPEAK_MESSAGE,
    SERVICE_SPEAK_MESSAGE_SOUNDBAR,
)
from .manager import SonosAssistantManager

ALL_SERVICES: tuple[str, ...] = (
    SERVICE_PLAY_RANDOM_RADIO,
    SERVICE_PLAY_MUSIC_FILE,
    SERVICE_SPEAK_MESSAGE,
    SERVICE_AI_ANNOUNCEMENT,
    SERVICE_SPEAK_MESSAGE_SOUNDBAR,
)

_ENTITY_OR_LIST = vol.Any(str, [str])

_TARGET_FIELDS: dict[Any, Any] = {
    vol.Optional("sonos_entity_id"): _ENTITY_OR_LIST,
    vol.Optional(ATTR_ENTITY_ID): _ENTITY_OR_LIST,
    vol.Optional(ATTR_DEVICE_ID): _ENTITY_OR_LIST,
    vol.Optional(ATTR_AREA_ID): _ENTITY_OR_LIST,
}

SCHEMA_PLAY_RANDOM_RADIO = vol.Schema(
    {
        **_TARGET_FIELDS,
        vol.Optional("volume_level"): vol.Coerce(float),
        vol.Optional("ignore_mute_switch", default=False): cv.boolean,
        vol.Optional("channel_name"): cv.string,
    },
    extra=vol.ALLOW_EXTRA,
)

SCHEMA_PLAY_MUSIC_FILE = vol.Schema(
    {
        **_TARGET_FIELDS,
        vol.Optional("volume_level"): vol.Coerce(float),
        vol.Required("filename"): cv.string,
        vol.Optional("ignore_mute_switch", default=False): cv.boolean,
    },
    extra=vol.ALLOW_EXTRA,
)

SCHEMA_SPEAK_MESSAGE = vol.Schema(
    {
        **_TARGET_FIELDS,
        vol.Optional("volume_level"): vol.Coerce(float),
        vol.Required("text_message"): cv.string,
        vol.Optional("ignore_mute_switch", default=False): cv.boolean,
        vol.Optional("restore_state", default=True): cv.boolean,
        vol.Optional("persona"): cv.string,
        vol.Optional("chime"): cv.boolean,
        vol.Optional("tts_entity_id"): cv.entity_id,
    },
    extra=vol.ALLOW_EXTRA,
)

SCHEMA_AI_ANNOUNCEMENT = vol.Schema(
    {
        **_TARGET_FIELDS,
        vol.Optional("volume_level"): vol.Coerce(float),
        vol.Required("event_message"): cv.string,
        vol.Optional("override_ai"): cv.boolean,
        vol.Optional("persona"): cv.string,
        vol.Optional("restore_state", default=True): cv.boolean,
        vol.Optional("ignore_mute_switch", default=False): cv.boolean,
        vol.Optional("chime"): cv.boolean,
    },
    extra=vol.ALLOW_EXTRA,
)

SCHEMA_SPEAK_MESSAGE_SOUNDBAR = vol.Schema(
    {
        **_TARGET_FIELDS,
        vol.Optional("volume_level"): vol.Coerce(float),
        vol.Required("text_message"): cv.string,
        vol.Optional("voice", default="sv-SE-Wavenet-A"): cv.string,
        vol.Optional("gender", default="female"): cv.string,
        vol.Optional("pitch", default=0.0): vol.Coerce(float),
        vol.Optional("speed", default=1.0): vol.Coerce(float),
        vol.Optional("persona_id", default="okänd"): cv.string,
        vol.Optional("persona"): cv.string,
        vol.Optional("restore_state", default=True): cv.boolean,
        vol.Optional("ignore_mute_switch", default=False): cv.boolean,
        vol.Optional("chime"): cv.boolean,
    },
    extra=vol.ALLOW_EXTRA,
)


def _get_active_manager(hass: HomeAssistant) -> SonosAssistantManager:
    """Hämta aktiv SonosAssistantManager från laddade konfigurationsposter."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise HomeAssistantError("Sonos Assistant är inte laddad.")
    manager: SonosAssistantManager = entries[0].runtime_data
    return manager


def _extract_target_media_players(
    hass: HomeAssistant, call: ServiceCall
) -> list[str] | None:
    """Plocka ut målhögtalare från entity_id, device_id eller area_id i ett ServiceCall."""
    result: list[str] = []

    raw_entities = call.data.get(ATTR_ENTITY_ID)
    if isinstance(raw_entities, str):
        result.append(raw_entities)
    elif isinstance(raw_entities, list):
        result.extend(str(item) for item in raw_entities if isinstance(item, str))

    # Om enhet eller område valts i UI-target: slå upp tillhörande media_player-entiteter
    raw_devices = call.data.get(ATTR_DEVICE_ID)
    device_ids: set[str] = set()
    if isinstance(raw_devices, str):
        device_ids.add(raw_devices)
    elif isinstance(raw_devices, list):
        device_ids.update(str(d) for d in raw_devices if isinstance(d, str))

    if device_ids:
        ent_reg = er.async_get(hass)
        for entry in ent_reg.entities.values():
            if (
                entry.device_id in device_ids
                and entry.domain == "media_player"
                and entry.disabled_by is None
                and entry.entity_id not in result
            ):
                result.append(entry.entity_id)

    return result or None


@callback
def async_register_services(hass: HomeAssistant) -> None:
    """Registrera samtliga 5 tjänster för Sonos Assistant om de inte redan finns."""
    if hass.services.has_service(DOMAIN, SERVICE_PLAY_RANDOM_RADIO):
        return

    async def _handle_play_random_radio(call: ServiceCall) -> None:
        """Hantera tjänsteanropet sonos_assistant.play_random_radio."""
        manager = _get_active_manager(hass)
        await manager.async_play_random_radio(
            sonos_entity_id=call.data.get("sonos_entity_id"),
            target_entities=_extract_target_media_players(hass, call),
            volume_level=call.data.get("volume_level"),
            ignore_mute_switch=bool(call.data.get("ignore_mute_switch", False)),
            channel_name=call.data.get("channel_name"),
        )

    async def _handle_play_music_file(call: ServiceCall) -> None:
        """Hantera tjänsteanropet sonos_assistant.play_music_file."""
        manager = _get_active_manager(hass)
        await manager.async_play_music_file(
            filename=str(call.data["filename"]),
            sonos_entity_id=call.data.get("sonos_entity_id"),
            target_entities=_extract_target_media_players(hass, call),
            volume_level=call.data.get("volume_level"),
            ignore_mute_switch=bool(call.data.get("ignore_mute_switch", False)),
        )

    async def _handle_speak_message(call: ServiceCall) -> None:
        """Hantera tjänsteanropet sonos_assistant.speak_message."""
        manager = _get_active_manager(hass)
        await manager.async_speak_message(
            text_message=str(call.data["text_message"]),
            sonos_entity_id=call.data.get("sonos_entity_id"),
            target_entities=_extract_target_media_players(hass, call),
            volume_level=call.data.get("volume_level"),
            ignore_mute_switch=bool(call.data.get("ignore_mute_switch", False)),
            restore_state=bool(call.data.get("restore_state", True)),
            persona=call.data.get("persona"),
            chime=call.data.get("chime"),
            tts_entity_id=call.data.get("tts_entity_id"),
        )

    async def _handle_ai_announcement(call: ServiceCall) -> None:
        """Hantera tjänsteanropet sonos_assistant.ai_announcement."""
        manager = _get_active_manager(hass)
        await manager.async_ai_announcement(
            event_message=str(call.data["event_message"]),
            sonos_entity_id=call.data.get("sonos_entity_id"),
            target_entities=_extract_target_media_players(hass, call),
            volume_level=call.data.get("volume_level"),
            override_ai=call.data.get("override_ai"),
            persona=call.data.get("persona"),
            restore_state=bool(call.data.get("restore_state", True)),
            ignore_mute_switch=bool(call.data.get("ignore_mute_switch", False)),
            chime=call.data.get("chime"),
        )

    async def _handle_speak_message_soundbar(call: ServiceCall) -> None:
        """Hantera tjänsteanropet sonos_assistant.speak_message_soundbar."""
        manager = _get_active_manager(hass)
        await manager.async_speak_message_soundbar(
            text_message=str(call.data["text_message"]),
            sonos_entity_id=call.data.get("sonos_entity_id"),
            target_entities=_extract_target_media_players(hass, call),
            volume_level=call.data.get("volume_level"),
            voice=str(call.data.get("voice", "sv-SE-Wavenet-A")),
            gender=str(call.data.get("gender", "female")),
            pitch=float(call.data.get("pitch", 0.0)),
            speed=float(call.data.get("speed", 1.0)),
            persona_id=str(call.data.get("persona_id", "okänd")),
            persona=call.data.get("persona"),
            restore_state=bool(call.data.get("restore_state", True)),
            ignore_mute_switch=bool(call.data.get("ignore_mute_switch", False)),
            chime=call.data.get("chime"),
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAY_RANDOM_RADIO,
        _handle_play_random_radio,
        schema=SCHEMA_PLAY_RANDOM_RADIO,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PLAY_MUSIC_FILE,
        _handle_play_music_file,
        schema=SCHEMA_PLAY_MUSIC_FILE,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SPEAK_MESSAGE,
        _handle_speak_message,
        schema=SCHEMA_SPEAK_MESSAGE,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_AI_ANNOUNCEMENT,
        _handle_ai_announcement,
        schema=SCHEMA_AI_ANNOUNCEMENT,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SPEAK_MESSAGE_SOUNDBAR,
        _handle_speak_message_soundbar,
        schema=SCHEMA_SPEAK_MESSAGE_SOUNDBAR,
    )


@callback
def async_unregister_services(hass: HomeAssistant) -> None:
    """Avregistrera alla 5 tjänster när sista konfigurationsposten laddats ur."""
    for srv in ALL_SERVICES:
        if hass.services.has_service(DOMAIN, srv):
            hass.services.async_remove(DOMAIN, srv)
