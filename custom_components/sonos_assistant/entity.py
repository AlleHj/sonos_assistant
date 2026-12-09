# Version: 2026-12-08 - Gemensam entitetsbasklass och DeviceInfo för Sonos Assistant
"""Gemensam entitetsbasklass som knyter alla plattformsentiteter till en sammanhållen enhet."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity import Entity

from . import SonosAssistantConfigEntry
from .const import DOMAIN, INTEGRATION_VERSION
from .manager import SonosAssistantManager


class SonosAssistantEntity(Entity):
    """Gemensam basklass för alla entiteter i Sonos Assistant."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self,
        entry: SonosAssistantConfigEntry,
        key: str,
    ) -> None:
        """Initiera basentiteten med unikt ID, översättningsnyckel och gemensam DeviceInfo."""
        self.entry = entry
        self.manager: SonosAssistantManager = entry.runtime_data
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key
        sw_version: str | None = INTEGRATION_VERSION
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="AlleHj",
            model="Sonos & AI Audio Assistant",
            entry_type=DeviceEntryType.SERVICE,
            sw_version=sw_version,
        )

    async def async_added_to_hass(self) -> None:
        """Registrera lyssnare mot SonosAssistantManager när entiteten läggs till i Home Assistant."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.manager.register_listener(self._async_handle_manager_update)
        )

    @callback
    def _async_handle_manager_update(self) -> None:
        """Skriv nytt entitetstillstånd till Home Assistant när managern signalerar ändring."""
        self.async_write_ha_state()
