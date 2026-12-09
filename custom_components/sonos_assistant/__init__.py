# Version: 2026-12-08 - Livscykelhantering, plattformar, tjänster och bakåtkompatibel migrering
"""Initiering och livscykelhantering för Sonos Assistant-integrationen."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_CONTEXT_ENTITIES,
    CONF_EXTRA_CONTEXT_SENSORS,
    CONF_GEMINI_MODEL,
    CONF_INDOOR_TEMP_SENSOR,
    CONF_OUTDOOR_TEMP_SENSOR,
    CONF_WEATHER_ENTITY,
    DEFAULT_GEMINI_MODEL,
    DOMAIN,
    LEGACY_GEMINI_MODELS,
    PLATFORMS,
    ContextEntityDict,
)
from .manager import SonosAssistantManager
from .services import async_register_services, async_unregister_services

type SonosAssistantConfigEntry = ConfigEntry[SonosAssistantManager]

_LEGACY_SINGLE_CONTEXT_KEYS: tuple[tuple[str, str], ...] = (
    (CONF_OUTDOOR_TEMP_SENSOR, "Utomhustemperatur"),
    (CONF_INDOOR_TEMP_SENSOR, "Inomhustemperatur"),
    (CONF_WEATHER_ENTITY, "Väder"),
)


def _migrate_dict_context_fields(store: dict[str, Any]) -> bool:
    """Konvertera eventuella äldre enskilda kontextsensornycklar i ett dict till context_entities."""
    changed = False
    existing_raw = store.get(CONF_CONTEXT_ENTITIES)
    migrated_list: list[ContextEntityDict] = (
        list(existing_raw) if isinstance(existing_raw, list) else []
    )
    known_ids = {item["entity_id"] for item in migrated_list if "entity_id" in item}

    for key, default_desc in _LEGACY_SINGLE_CONTEXT_KEYS:
        if key in store:
            val = store.pop(key)
            changed = True
            if isinstance(val, str) and val.strip() and val.strip() not in known_ids:
                ent_id = val.strip()
                migrated_list.append({"description": default_desc, "entity_id": ent_id})
                known_ids.add(ent_id)

    if CONF_EXTRA_CONTEXT_SENSORS in store:
        extras = store.pop(CONF_EXTRA_CONTEXT_SENSORS)
        changed = True
        if isinstance(extras, list):
            for extra_id in extras:
                if (
                    isinstance(extra_id, str)
                    and extra_id.strip()
                    and extra_id.strip() not in known_ids
                ):
                    cleaned = extra_id.strip()
                    migrated_list.append({"description": cleaned, "entity_id": cleaned})
                    known_ids.add(cleaned)

    if changed and migrated_list:
        store[CONF_CONTEXT_ENTITIES] = migrated_list

    return changed


@callback
def _async_migrate_legacy_config(
    hass: HomeAssistant, entry: SonosAssistantConfigEntry
) -> None:
    """Migrera automatiskt utfasade Gemini 2.x-modeller och äldre kontextsensorfält."""
    new_data = dict(entry.data)
    new_options = dict(entry.options)
    changed = False

    if new_data.get(CONF_GEMINI_MODEL) in LEGACY_GEMINI_MODELS:
        new_data[CONF_GEMINI_MODEL] = DEFAULT_GEMINI_MODEL
        changed = True

    if new_options.get(CONF_GEMINI_MODEL) in LEGACY_GEMINI_MODELS:
        new_options[CONF_GEMINI_MODEL] = DEFAULT_GEMINI_MODEL
        changed = True

    if _migrate_dict_context_fields(new_data):
        changed = True
    if _migrate_dict_context_fields(new_options):
        changed = True

    if changed:
        hass.config_entries.async_update_entry(
            entry, data=new_data, options=new_options
        )


async def async_setup_entry(
    hass: HomeAssistant, entry: SonosAssistantConfigEntry
) -> bool:
    """Konfigurera Sonos Assistant från en ConfigEntry med typad runtime_data."""
    _async_migrate_legacy_config(hass, entry)
    manager = SonosAssistantManager(hass, entry)
    manager.async_start()
    entry.runtime_data = manager
    entry.async_on_unload(manager.async_stop)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_register_services(hass)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SonosAssistantConfigEntry
) -> bool:
    """Ladda ur samtliga plattformar och avregistrera tjänster om sista posten tas bort."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        entry.runtime_data.async_stop()
        remaining = [
            loaded
            for loaded in hass.config_entries.async_loaded_entries(DOMAIN)
            if loaded.entry_id != entry.entry_id
        ]
        if not remaining:
            async_unregister_services(hass)
    return unload_ok
