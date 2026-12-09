# Version: 2026-12-08 - Sensor-entitet för Senaste meddelande med RestoreSensor och attribut
"""Sensor-plattform för Sonos Assistant som visar senaste upplästa meddelande och metadata."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import RestoreSensor
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SonosAssistantConfigEntry
from .const import (
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_SPOKEN_TEXT,
    ATTR_TIDPUNKT,
)
from .entity import SonosAssistantEntity

_RESTORED_ATTR_KEYS: tuple[str, ...] = (
    ATTR_SPOKEN_TEXT,
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_TIDPUNKT,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Konfigurera sensor-entiteten för Sonos Assistant."""
    _ = hass
    async_add_entities([SonosAssistantLastMessageSensor(entry)])


class SonosAssistantLastMessageSensor(SonosAssistantEntity, RestoreSensor):
    """Sensor som exponerar senaste upplästa meddelande samt attributen för utropet."""

    _attr_icon = "mdi:message-text-clock"

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera sensorn Senaste meddelande."""
        super().__init__(entry, "last_message")

    @property
    def native_value(self) -> str | None:
        """Returnera senaste meddelandet (trunkerat till högst 255 tecken)."""
        return self.manager.last_message_state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Returnera spoken_text, original_message, persona, speaker och tidpunkt."""
        return dict(self.manager.last_message_attributes)

    async def async_added_to_hass(self) -> None:
        """Återställ senast upplästa meddelande och attribut vid omstart av Home Assistant."""
        await super().async_added_to_hass()
        last_sensor = await self.async_get_last_sensor_data()
        if (
            last_sensor is not None
            and isinstance(last_sensor.native_value, str)
            and self.manager.last_message_state is None
        ):
            self.manager.last_message_state = last_sensor.native_value[:255]

        last_state = await self.async_get_last_state()
        if last_state is not None:
            for attr_key in _RESTORED_ATTR_KEYS:
                if (
                    self.manager.last_message_attributes.get(attr_key) is None
                    and attr_key in last_state.attributes
                ):
                    raw_val = last_state.attributes.get(attr_key)
                    self.manager.last_message_attributes[attr_key] = (
                        str(raw_val) if raw_val is not None else None
                    )
