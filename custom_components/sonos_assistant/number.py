# Version: 2026-12-08 - Number-entitet för Standardvolym (%) med tillståndsåterställning
"""Number-plattform för Sonos Assistant (Standardvolym i procent)."""

from __future__ import annotations

from homeassistant.components.number import NumberMode, RestoreNumber
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SonosAssistantConfigEntry
from .entity import SonosAssistantEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Konfigurera number-entiteten för Sonos Assistant."""
    _ = hass
    async_add_entities([SonosAssistantDefaultVolumeNumber(entry)])


class SonosAssistantDefaultVolumeNumber(SonosAssistantEntity, RestoreNumber):
    """Reglage för standardvolym (0–100 %) med persistens över omstarter."""

    _attr_icon = "mdi:knob"
    _attr_native_min_value = 0.0
    _attr_native_max_value = 100.0
    _attr_native_step = 1.0
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera reglaget för Standardvolym."""
        super().__init__(entry, "default_volume")

    @property
    def native_value(self) -> float:
        """Returnera aktuell standardvolym i procent."""
        return float(self.manager.default_volume_percent)

    async def async_added_to_hass(self) -> None:
        """Återställ senast inställda standardvolym vid omstart av Home Assistant."""
        await super().async_added_to_hass()
        last_num = await self.async_get_last_number_data()
        if last_num is not None and last_num.native_value is not None:
            restored = round(float(last_num.native_value))
            self.manager.default_volume_percent = max(0, min(100, restored))

    async def async_set_native_value(self, value: float) -> None:
        """Sätt ny standardvolym i procent."""
        self.manager.default_volume_percent = max(0, min(100, round(value)))
        self.manager.notify_listeners()
