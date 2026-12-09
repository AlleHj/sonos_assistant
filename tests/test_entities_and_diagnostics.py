# Version: 2026-12-08 - Enhetstester för dashboard-entiteter, tillståndsåterställning och diagnostik
"""Tester för Delmål 4: entity.py, switch.py, select.py, button.py, number.py, sensor.py och diagnostics.py."""

from __future__ import annotations

import json
from copy import deepcopy
from typing import Any

import pytest
from homeassistant.components.diagnostics import REDACTED
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, ServiceCall, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    mock_restore_cache_with_extra_data,
)

from custom_components.sonos_assistant.const import (
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_SPOKEN_TEXT,
    ATTR_TIDPUNKT,
    CONF_DEFAULT_SPEAKER,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
    CONF_PERSONAS,
    CONF_RADIO_CHANNELS,
    DEFAULT_PERSONAS,
    DEFAULT_RADIO_CHANNELS,
    DOMAIN,
    PERSONA_RANDOM_OPTION,
)
from custom_components.sonos_assistant.diagnostics import (
    async_get_config_entry_diagnostics,
)


def _find_entity_id(registry: er.EntityRegistry, domain: str, suffix: str) -> str:
    """Hitta ett registrerat entity_id utifrån domän och unique_id-suffix."""
    for entry in registry.entities.values():
        if entry.domain == domain and entry.unique_id.endswith(f"_{suffix}"):
            return entry.entity_id
    raise AssertionError(f"Hittade inte entitet för {domain} med suffix _{suffix}")


def _register_basic_media_services(
    hass: HomeAssistant, calls: list[tuple[str, str, dict[str, Any]]]
) -> None:
    """Registrera enkla mock-tjänster för media_player och tts."""

    def _make(dom: str, srv: str) -> Any:
        async def _handler(call: ServiceCall) -> None:
            data = dict(call.data)
            calls.append((dom, srv, data))
            if dom == "tts" and srv == "speak":
                mp = data.get("media_player_entity_id")
                ent = mp[0] if isinstance(mp, list) else mp
                if isinstance(ent, str):
                    hass.states.async_set(ent, "playing")
                    hass.states.async_set(ent, "idle")

        return _handler

    for srv in ("unjoin", "join", "volume_set", "play_media"):
        hass.services.async_register("media_player", srv, _make("media_player", srv))
    hass.services.async_register("tts", "speak", _make("tts", "speak"))


async def test_all_seven_entities_share_one_device_and_work_interactively(
    hass: HomeAssistant,
) -> None:
    """Verifiera att alla 7 entiteter skapas under samma enhet och styr SonosAssistantManager."""
    calls: list[tuple[str, str, dict[str, Any]]] = []
    _register_basic_media_services(hass, calls)

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data={
            CONF_DEFAULT_SPEAKER: "media_player.kok",
            CONF_GEMINI_API_KEY: "super_hemlig_nyckel_999",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
        options={
            CONF_GEMINI_API_KEY: "annan_hemlig_nyckel_888",
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.start_timeout = 0.02
    entry.runtime_data.playback_timeout = 0.02

    ent_reg = er.async_get(hass)
    dev_reg = dr.async_get(hass)

    mute_id = _find_entity_id(ent_reg, "switch", "mute")
    ai_id = _find_entity_id(ent_reg, "switch", "ai_rewrite")
    persona_id = _find_entity_id(ent_reg, "select", "persona")
    radio_id = _find_entity_id(ent_reg, "select", "radio_channel")
    btn_id = _find_entity_id(ent_reg, "button", "play_random_radio")
    vol_id = _find_entity_id(ent_reg, "number", "default_volume")
    sensor_id = _find_entity_id(ent_reg, "sensor", "last_message")

    all_ids = [mute_id, ai_id, persona_id, radio_id, btn_id, vol_id, sensor_id]
    device_ids: set[str | None] = set()
    for eid in all_ids:
        reg_entry = ent_reg.async_get(eid)
        assert reg_entry is not None
        device_ids.add(reg_entry.device_id)
    assert len(device_ids) == 1
    device_id = next(iter(device_ids))
    assert device_id is not None
    device = dev_reg.async_get(device_id)
    assert device is not None
    assert device.name == "Sonos Assistant"

    # Kontrollera standardvärden
    mute_st = hass.states.get(mute_id)
    ai_st = hass.states.get(ai_id)
    persona_st = hass.states.get(persona_id)
    vol_st = hass.states.get(vol_id)
    assert mute_st is not None and mute_st.state == STATE_OFF
    assert ai_st is not None and ai_st.state == STATE_ON
    assert persona_st is not None and persona_st.state == PERSONA_RANDOM_OPTION
    assert vol_st is not None and vol_st.state == "30.0"

    # Ändra standardvolym via number.set_value -> 42 %
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: vol_id, "value": 42},
        blocking=True,
    )
    assert entry.runtime_data.default_volume_percent == 42
    vol_st_after = hass.states.get(vol_id)
    assert vol_st_after is not None and vol_st_after.state == "42.0"

    # Tryck på knappen Spela slumpmässig radio -> använder volym 0.42 och uppdaterar radio-select
    await hass.services.async_call(
        "button",
        "press",
        {ATTR_ENTITY_ID: btn_id},
        blocking=True,
    )
    vol_calls = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "volume_set"
    ]
    assert vol_calls[-1]["volume_level"] == pytest.approx(0.42)
    radio_st = hass.states.get(radio_id)
    assert (
        radio_st is not None
        and radio_st.state == entry.runtime_data.selected_radio_channel
    )

    # Välj radiokanal via select.select_option -> startar direkt uppspelning av RIX FM
    calls.clear()
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: radio_id, "option": "RIX FM"},
        blocking=True,
    )
    radio_st_rix = hass.states.get(radio_id)
    assert radio_st_rix is not None and radio_st_rix.state == "RIX FM"
    assert any(dom == "media_player" and srv == "play_media" for dom, srv, _ in calls)

    # Slå av AI-omskrivning och välj personlighet "gangster" via dashboard-entiteterna
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: ai_id}, blocking=True
    )
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: persona_id, "option": "gangster"},
        blocking=True,
    )
    assert entry.runtime_data.ai_rewrite_enabled is False
    assert entry.runtime_data.selected_persona == "gangster"

    # Kör ai_announcement utan override_ai -> ska följa switchen (ingen Gemini-omskrivning) och uppdatera sensorn
    await entry.runtime_data.async_ai_announcement(event_message="Ytterdörren är öppen")
    sensor_state = hass.states.get(sensor_id)
    assert sensor_state is not None
    assert sensor_state.state == "Ytterdörren är öppen"
    assert sensor_state.attributes[ATTR_SPOKEN_TEXT] == "Ytterdörren är öppen"
    assert sensor_state.attributes[ATTR_ORIGINAL_MESSAGE] == "Ytterdörren är öppen"
    assert sensor_state.attributes[ATTR_PERSONA] == "gangster"
    assert sensor_state.attributes[ATTR_SPEAKER] == "media_player.kok"
    assert sensor_state.attributes[ATTR_TIDPUNKT] is not None

    # Testa Tyst läge på/av via switch
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: mute_id}, blocking=True
    )
    assert entry.runtime_data.mute_enabled is True
    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: mute_id}, blocking=True
    )
    assert entry.runtime_data.mute_enabled is False
    await hass.services.async_call(
        "switch", "turn_on", {ATTR_ENTITY_ID: ai_id}, blocking=True
    )
    assert entry.runtime_data.ai_rewrite_enabled is True

    # Verifiera diagnostik och att API-nyckeln är helt maskerad i både data och options
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["entry"]["data"][CONF_GEMINI_API_KEY] == REDACTED
    assert diag["entry"]["options"][CONF_GEMINI_API_KEY] == REDACTED
    serialized = json.dumps(diag)
    assert "super_hemlig_nyckel_999" not in serialized
    assert "annan_hemlig_nyckel_888" not in serialized
    assert diag["runtime_state"]["persona_count"] == 16
    assert diag["runtime_state"]["radio_channel_count"] == 5

    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_restore_state_across_restart_for_all_persistent_entities(
    hass: HomeAssistant,
) -> None:
    """Verifiera att switch, select, number och sensor återställer sparade tillstånd vid omstart."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        entry_id="test_restore_entry",
        data={
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
    )

    saved_attrs = {
        ATTR_SPOKEN_TEXT: "Sparad uppläst text",
        ATTR_ORIGINAL_MESSAGE: "Sparat original",
        ATTR_PERSONA: "filosof",
        ATTR_SPEAKER: "media_player.vardagsrum",
        ATTR_TIDPUNKT: "2026-12-08T18:00:00+00:00",
    }

    mock_restore_cache_with_extra_data(
        hass,
        [
            (State("switch.sonos_assistant_mute_mode", STATE_ON), None),
            (State("switch.sonos_assistant_ai_rewrite_active", STATE_OFF), None),
            (State("select.sonos_assistant_ai_personality", "filosof"), None),
            (State("select.sonos_assistant_radio_channel", "Lugna Favoriter"), None),
            (
                State("number.sonos_assistant_default_volume", "55"),
                {
                    "native_max_value": 100.0,
                    "native_min_value": 0.0,
                    "native_step": 1.0,
                    "native_unit_of_measurement": "%",
                    "native_value": 55.0,
                },
            ),
            (
                State(
                    "sensor.sonos_assistant_last_message",
                    "Sparad uppläst text",
                    saved_attrs,
                ),
                {
                    "native_unit_of_measurement": None,
                    "native_value": "Sparad uppläst text",
                },
            ),
        ],
    )

    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    mgr = entry.runtime_data
    assert mgr.mute_enabled is True
    assert mgr.ai_rewrite_enabled is False
    assert mgr.selected_persona == "filosof"
    assert mgr.selected_radio_channel == "Lugna Favoriter"
    assert mgr.default_volume_percent == 55
    assert mgr.last_message_state == "Sparad uppläst text"
    assert mgr.last_message_attributes == saved_attrs

    # Välj radiokanal när ingen standardhögtalare är konfigurerad -> ska uppdatera val utan fel
    ent_reg = er.async_get(hass)
    radio_id = _find_entity_id(ent_reg, "select", "radio_channel")
    await hass.services.async_call(
        "select",
        "select_option",
        {ATTR_ENTITY_ID: radio_id, "option": "Dansbandskanalen"},
        blocking=True,
    )
    assert mgr.selected_radio_channel == "Dansbandskanalen"

    assert await hass.config_entries.async_unload(entry.entry_id)
