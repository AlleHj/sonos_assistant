# Version: 2026-12-08 - End-to-end-tester för samtliga 5 tjänster och services.yaml
"""Tester för Delmål 5: alla 5 tjänster i services.py och services.yaml."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from homeassistant.const import ATTR_DEVICE_ID, ATTR_ENTITY_ID
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util.yaml import load_yaml_dict
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.sonos_assistant.const import (
    ATTR_ORIGINAL_MESSAGE,
    ATTR_PERSONA,
    ATTR_SPEAKER,
    ATTR_SPOKEN_TEXT,
    CONF_CLOUD_TTS_ENTITY,
    CONF_DEFAULT_SPEAKER,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
    CONF_MUSIC_LIBRARY_PATH,
    CONF_PERSONAS,
    CONF_RADIO_CHANNELS,
    CONF_SOUNDBAR_CAST,
    CONF_SOUNDBAR_CONTROL,
    DEFAULT_PERSONAS,
    DEFAULT_RADIO_CHANNELS,
    DOMAIN,
    SERVICE_AI_ANNOUNCEMENT,
    SERVICE_PLAY_MUSIC_FILE,
    SERVICE_PLAY_RANDOM_RADIO,
    SERVICE_SPEAK_MESSAGE,
    SERVICE_SPEAK_MESSAGE_SOUNDBAR,
)
from custom_components.sonos_assistant.services import ALL_SERVICES

SERVICES_YAML_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "sonos_assistant"
    / "services.yaml"
)


def _register_mock_media_stack(
    hass: HomeAssistant, calls: list[tuple[str, str, dict[str, Any]]]
) -> None:
    """Registrera mockade media_player-, tts- och sonos-tjänster för end-to-end-test."""

    def _make(domain: str, service: str) -> Any:
        async def _handler(call: ServiceCall) -> None:
            data = dict(call.data)
            calls.append((domain, service, data))
            if domain == "media_player" and service == "turn_on":
                ent = data.get("entity_id")
                if isinstance(ent, str):
                    hass.states.async_set(ent, "idle")
            elif domain == "tts" and service == "speak":
                mp = data.get("media_player_entity_id")
                ent = mp[0] if isinstance(mp, list) else mp
                if isinstance(ent, str):
                    hass.states.async_set(ent, "playing")
                    hass.states.async_set(ent, "idle")

        return _handler

    for srv in ("unjoin", "join", "volume_set", "play_media", "turn_on", "turn_off"):
        hass.services.async_register("media_player", srv, _make("media_player", srv))
    hass.services.async_register("tts", "speak", _make("tts", "speak"))
    for srv in ("snapshot", "restore"):
        hass.services.async_register("sonos", srv, _make("sonos", srv))


def test_services_yaml_has_only_entity_targets() -> None:
    """Verifiera att services.yaml innehåller alla 5 tjänster och endast entity:-filter på target:."""
    data = load_yaml_dict(str(SERVICES_YAML_PATH))
    assert set(data.keys()) == set(ALL_SERVICES)
    for srv_name, srv_def in data.items():
        assert isinstance(srv_def, dict), srv_name
        target = srv_def.get("target")
        if target is not None:
            assert "device" not in target, f"Förbjudet device-filter på {srv_name}"
            assert "entity" in target


async def test_all_five_services_backward_compatible_and_extended(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Verifiera alla 5 tjänster med både sonos.py-parametrar och nya multi-room/persona/restore-funktioner."""
    calls: list[tuple[str, str, dict[str, Any]]] = []
    _register_mock_media_stack(hass, calls)

    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data={
            CONF_DEFAULT_SPEAKER: "media_player.kok",
            CONF_SOUNDBAR_CONTROL: "media_player.q_series_soundbar_smartthings",
            CONF_SOUNDBAR_CAST: "media_player.q_series_soundbar_google_cast",
            CONF_MUSIC_LIBRARY_PATH: "x-file-cifs://192.168.1.187/Music/",
            CONF_DEFAULT_TTS_ENTITY: "tts.google_translate_sv_se",
            CONF_CLOUD_TTS_ENTITY: "tts.google_cloud",
            CONF_GEMINI_API_KEY: "test_api_key",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.start_timeout = 0.02
    entry.runtime_data.playback_timeout = 0.02

    for srv in ALL_SERVICES:
        assert hass.services.has_service(DOMAIN, srv)

    # 1. play_random_radio (bakåtkompatibelt + multi-room via target + specifik kanal + felhantering)
    await hass.services.async_call(
        DOMAIN,
        SERVICE_PLAY_RANDOM_RADIO,
        {
            "sonos_entity_id": "media_player.kok",
            "volume_level": 0.25,
            "ignore_mute_switch": False,
        },
        blocking=True,
    )
    assert any(dom == "media_player" and srv == "play_media" for dom, srv, _ in calls)

    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_PLAY_RANDOM_RADIO,
        {
            ATTR_ENTITY_ID: ["media_player.kok", "media_player.sovrum"],
            "channel_name": "NRJ Sverige",
        },
        blocking=True,
    )
    assert any(dom == "media_player" and srv == "join" for dom, srv, _ in calls)

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_PLAY_RANDOM_RADIO,
            {"channel_name": "Okänd Kanal"},
            blocking=True,
        )

    # 2. play_music_file (bakåtkompatibelt + fel vid tomt filnamn)
    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_PLAY_MUSIC_FILE,
        {
            "sonos_entity_id": "media_player.kok",
            "volume_level": 0.35,
            "filename": "morgon.mp3",
            "ignore_mute_switch": True,
        },
        blocking=True,
    )
    play_data = [
        d for dom, srv, d in calls if dom == "media_player" and srv == "play_media"
    ]
    assert (
        play_data[-1]["media_content_id"]
        == "x-file-cifs://192.168.1.187/Music/morgon.mp3"
    )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_PLAY_MUSIC_FILE,
            {"filename": "   "},
            blocking=True,
        )

    # 3. speak_message (bakåtkompatibelt + restore_state=True som standard + tts_entity_id-override)
    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_SPEAK_MESSAGE,
        {
            "sonos_entity_id": "media_player.kok",
            "volume_level": 0.4,
            "text_message": "Kaffet är klart!",
            "tts_entity_id": "tts.piper",
        },
        blocking=True,
    )
    called_pairs = [(dom, srv) for dom, srv, _ in calls]
    assert ("sonos", "snapshot") in called_pairs
    assert ("tts", "speak") in called_pairs
    assert ("sonos", "restore") in called_pairs

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SPEAK_MESSAGE,
            {"text_message": "   "},
            blocking=True,
        )

    # 4. ai_announcement (override_ai=True + override_ai=False mot Sonos multi-room med specifik persona)
    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_AI_ANNOUNCEMENT,
        {
            "volume_level": 0.3,
            "event_message": "Posten har kommit",
            "override_ai": True,
        },
        blocking=True,
    )
    assert (
        entry.runtime_data.last_message_attributes[ATTR_SPOKEN_TEXT]
        == "Posten har kommit"
    )
    assert (
        entry.runtime_data.last_message_attributes[ATTR_SPEAKER]
        == "media_player.q_series_soundbar_google_cast"
    )

    aioclient_mock.post(
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-4-hydrogen:generateContent",
        json={
            "candidates": [
                {"content": {"parts": [{"text": "GIVAKT! DÖRREN ÄR ÖPPEN!"}]}}
            ]
        },
    )
    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_AI_ANNOUNCEMENT,
        {
            "sonos_entity_id": ["media_player.kok", "media_player.hall"],
            "event_message": "Dörren är öppen",
            "override_ai": False,
            "persona": "militarbefal",
            "restore_state": True,
        },
        blocking=True,
    )
    assert (
        entry.runtime_data.last_message_attributes[ATTR_SPOKEN_TEXT]
        == "GIVAKT! DÖRREN ÄR ÖPPEN!"
    )
    assert (
        entry.runtime_data.last_message_attributes[ATTR_ORIGINAL_MESSAGE]
        == "Dörren är öppen"
    )
    assert entry.runtime_data.last_message_attributes[ATTR_PERSONA] == "militarbefal"
    assert (
        entry.runtime_data.last_message_attributes[ATTR_SPEAKER]
        == "media_player.kok, media_player.hall"
    )

    # 5. speak_message_soundbar (både Soundbar Cast och åsidosatt högtalare via device_id + persona)
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    ext_device = dev_reg.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("sonos", "rincon_vardagsrum")},
        name="Vardagsrum Sonos",
    )
    ext_mp = ent_reg.async_get_or_create(
        "media_player",
        "sonos",
        "rincon_vardagsrum_mp",
        device_id=ext_device.id,
        suggested_object_id="vardagsrum_sonos",
    )

    calls.clear()
    await hass.services.async_call(
        DOMAIN,
        SERVICE_SPEAK_MESSAGE_SOUNDBAR,
        {
            ATTR_DEVICE_ID: ext_device.id,
            "text_message": "Test via enhetsmål",
            "persona": "poet",
            "restore_state": False,
        },
        blocking=True,
    )
    assert entry.runtime_data.last_message_attributes[ATTR_SPEAKER] == ext_mp.entity_id
    assert entry.runtime_data.last_message_attributes[ATTR_PERSONA] == "poet"

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SPEAK_MESSAGE_SOUNDBAR,
            {"text_message": "  "},
            blocking=True,
        )

    # Verifiera att tjänsterna avregistreras rent när konfigurationsposten laddas ur
    assert await hass.config_entries.async_unload(entry.entry_id)
    for srv in ALL_SERVICES:
        assert not hass.services.has_service(DOMAIN, srv)


async def test_service_raises_when_no_speaker_configured_or_passed(
    hass: HomeAssistant,
) -> None:
    """Verifiera tydligt ServiceValidationError om varken anropshögtalare eller standardhögtalare finns."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data={
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SPEAK_MESSAGE,
            {"text_message": "Hej utan högtalare"},
            blocking=True,
        )

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            SERVICE_AI_ANNOUNCEMENT,
            {"event_message": "Händelse utan högtalare"},
            blocking=True,
        )

    assert await hass.config_entries.async_unload(entry.entry_id)
