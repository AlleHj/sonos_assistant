# Version: 2026-12-08 - Button-entitet för Spela slumpmässig radio
"""Button-plattform för Sonos Assistant som startar slumpmässig radiouppspelning."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SonosAssistantConfigEntry
from .entity import SonosAssistantEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Konfigurera button-entiteten för Sonos Assistant."""
    _ = hass
    async_add_entities([SonosAssistantRandomRadioButton(entry)])


class SonosAssistantRandomRadioButton(SonosAssistantEntity, ButtonEntity):
    """Knapp för att spela en slumpmässig radiokanal på standardhögtalaren."""

    _attr_icon = "mdi:radio"

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera knappen för Spela slumpmässig radio."""
        super().__init__(entry, "play_random_radio")

    async def async_press(self) -> None:
        """Starta uppspelning av en slumpmässig radiokanal utan direkt upprepning."""
        await self.manager.async_play_random_radio()
