# Version: 2026-12-08 - Switch-entiteter för Tyst läge och AI-omskrivning aktiv
"""Switch-plattform för Sonos Assistant (Tyst läge och AI-omskrivning aktiv)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import SonosAssistantConfigEntry
from .entity import SonosAssistantEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Konfigurera switch-entiteterna för Sonos Assistant."""
    _ = hass
    async_add_entities(
        [
            SonosAssistantMuteSwitch(entry),
            SonosAssistantAiRewriteSwitch(entry),
        ]
    )


class SonosAssistantMuteSwitch(SonosAssistantEntity, SwitchEntity, RestoreEntity):
    """Brytare för internt tyst läge som stoppar ljud- och AI-utrop."""

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera brytaren för Tyst läge."""
        super().__init__(entry, "mute")

    @property
    def icon(self) -> str:
        """Returnera dynamisk ikon beroende på om tyst läge är aktiverat."""
        return "mdi:volume-off" if self.is_on else "mdi:volume-high"

    @property
    def is_on(self) -> bool:
        """Returnera True om internt tyst läge är aktiverat."""
        return self.manager.mute_enabled

    async def async_added_to_hass(self) -> None:
        """Återställ senast sparade tillstånd efter omstart av Home Assistant."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            self.manager.mute_enabled = last_state.state == STATE_ON

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Aktivera internt tyst läge."""
        _ = kwargs
        self.manager.mute_enabled = True
        self.manager.notify_listeners()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Inaktivera internt tyst läge."""
        _ = kwargs
        self.manager.mute_enabled = False
        self.manager.notify_listeners()


class SonosAssistantAiRewriteSwitch(SonosAssistantEntity, SwitchEntity, RestoreEntity):
    """Brytare som styr om ai_announcement ska använda Google Gemini-omskrivning som standard."""

    _attr_icon = "mdi:creation"

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera brytaren för AI-omskrivning aktiv."""
        super().__init__(entry, "ai_rewrite")

    @property
    def is_on(self) -> bool:
        """Returnera True om AI-omskrivning är aktiv som standard."""
        return self.manager.ai_rewrite_enabled

    async def async_added_to_hass(self) -> None:
        """Återställ senast sparade tillstånd efter omstart av Home Assistant."""
        await super().async_added_to_hass()
        if (last_state := await self.async_get_last_state()) is not None:
            self.manager.ai_rewrite_enabled = last_state.state == STATE_ON

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Aktivera AI-omskrivning som standard."""
        _ = kwargs
        self.manager.ai_rewrite_enabled = True
        self.manager.notify_listeners()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stäng av AI-omskrivning så att originaltext läses upp med karaktärsröst."""
        _ = kwargs
        self.manager.ai_rewrite_enabled = False
        self.manager.notify_listeners()
