# Version: 2026-12-08 - Select-entiteter för AI-personlighet och Radiokanal
"""Select-plattform för val av AI-personlighet (inkl. Slumpmässig) och Radiokanal."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import SonosAssistantConfigEntry
from .const import CONF_DEFAULT_SPEAKER, CONF_SOUNDBAR_CAST, PERSONA_RANDOM_OPTION
from .entity import SonosAssistantEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: SonosAssistantConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Konfigurera select-entiteterna för Sonos Assistant."""
    _ = hass
    async_add_entities(
        [
            SonosAssistantPersonaSelect(entry),
            SonosAssistantRadioSelect(entry),
        ]
    )


class SonosAssistantPersonaSelect(SonosAssistantEntity, SelectEntity, RestoreEntity):
    """Väljare för standardmässig AI-personlighet inklusive alternativet Slumpmässig."""

    _attr_icon = "mdi:drama-masks"

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera personlighetsväljaren."""
        super().__init__(entry, "persona")

    @property
    def options(self) -> list[str]:
        """Returnera Slumpmässig följt av samtliga konfigurerade AI-personligheter."""
        return [
            PERSONA_RANDOM_OPTION,
            *(persona["id"] for persona in self.manager.personas),
        ]

    @property
    def current_option(self) -> str | None:
        """Returnera nuvarande valda AI-personlighet."""
        opts = self.options
        if self.manager.selected_persona in opts:
            return self.manager.selected_persona
        return PERSONA_RANDOM_OPTION

    async def async_added_to_hass(self) -> None:
        """Återställ senast valda personlighet om den fortfarande existerar."""
        await super().async_added_to_hass()
        if (
            last_state := await self.async_get_last_state()
        ) is not None and last_state.state in self.options:
            self.manager.selected_persona = last_state.state

    async def async_select_option(self, option: str) -> None:
        """Uppdatera vald AI-personlighet från dashboarden."""
        self.manager.selected_persona = option
        self.manager.notify_listeners()


class SonosAssistantRadioSelect(SonosAssistantEntity, SelectEntity, RestoreEntity):
    """Väljare för konfigurerade radiokanaler."""

    _attr_icon = "mdi:radio-fm"

    def __init__(self, entry: SonosAssistantConfigEntry) -> None:
        """Initiera radiokanalsväljaren."""
        super().__init__(entry, "radio_channel")

    @property
    def options(self) -> list[str]:
        """Returnera namnen på alla konfigurerade radiokanaler."""
        return [channel["name"] for channel in self.manager.radio_channels]

    @property
    def current_option(self) -> str | None:
        """Returnera nuvarande valda eller senast spelade radiokanal."""
        opts = self.options
        if not opts:
            return None
        if self.manager.selected_radio_channel in opts:
            return self.manager.selected_radio_channel
        return opts[0]

    async def async_added_to_hass(self) -> None:
        """Återställ senast valda radiokanal om den fortfarande existerar."""
        await super().async_added_to_hass()
        if (
            last_state := await self.async_get_last_state()
        ) is not None and last_state.state in self.options:
            self.manager.selected_radio_channel = last_state.state

    async def async_select_option(self, option: str) -> None:
        """Välj radiokanal och starta uppspelning direkt om standardhögtalare och tjänst finns."""
        self.manager.selected_radio_channel = option
        self.manager.notify_listeners()

        has_speaker = bool(
            str(
                self.manager.config.get(CONF_DEFAULT_SPEAKER)
                or self.manager.config.get(CONF_SOUNDBAR_CAST)
                or ""
            ).strip()
        )
        if has_speaker and self.hass.services.has_service("media_player", "play_media"):
            await self.manager.async_play_random_radio(channel_name=option)
