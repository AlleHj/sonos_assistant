# Version: 2026-12-08 - Diagnostikexport med maskerad Gemini API-nyckel
"""Diagnostikstöd för Sonos Assistant med maskering av känsliga uppgifter."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import SonosAssistantConfigEntry
from .const import CONF_GEMINI_API_KEY

TO_REDACT: frozenset[str] = frozenset(
    {
        CONF_GEMINI_API_KEY,
        "api_key",
    }
)


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
) -> dict[str, Any]:
    """Returnera diagnostikdata för en konfigurationspost med maskerad API-nyckel."""
    _ = hass
    manager = entry.runtime_data

    return {
        "entry": {
            "entry_id": entry.entry_id,
            "title": entry.title,
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": async_redact_data(dict(entry.options), TO_REDACT),
        },
        "runtime_state": {
            "mute_enabled": manager.mute_enabled,
            "ai_rewrite_enabled": manager.ai_rewrite_enabled,
            "selected_persona": manager.selected_persona,
            "selected_radio_channel": manager.selected_radio_channel,
            "default_volume_percent": manager.default_volume_percent,
            "night_mode_active": manager.is_night_mode_active(),
            "queue_size": manager.queue_size,
            "radio_channel_count": len(manager.radio_channels),
            "persona_count": len(manager.personas),
            "last_message_state": manager.last_message_state,
            "last_message_attributes": dict(manager.last_message_attributes),
        },
    }
