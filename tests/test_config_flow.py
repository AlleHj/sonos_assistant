# Version: 2026-12-08 - Heltäckande tester för uppdelat ConfigFlow och OptionsFlow med visuella listor
"""Enhetstester för ConfigFlow och OptionsFlow (5 undersidor, visuella listor, regissörsprompt och smarta timeouts)."""

from __future__ import annotations

from copy import deepcopy

from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.sonos_assistant.config_flow import (
    CONF_CONFIGURE_ADVANCED,
    CONF_RESET_DEFAULTS,
    CONF_RESET_DIRECTOR_PROMPT,
)
from custom_components.sonos_assistant.const import (
    CONF_CACHE_AI_TTS,
    CONF_CHIME_ENABLED,
    CONF_CHIME_MEDIA_ID,
    CONF_CHIME_MEDIA_TYPE,
    CONF_CLOUD_TTS_ENTITY,
    CONF_CONTEXT_ENTITIES,
    CONF_DEFAULT_SPEAKER,
    CONF_DEFAULT_TTS_ENTITY,
    CONF_DIRECTOR_PROMPT,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
    CONF_GEMINI_TIMEOUT,
    CONF_MUSIC_LIBRARY_PATH,
    CONF_MUTE_SWITCH_ENTITY,
    CONF_NIGHT_MODE_ENABLED,
    CONF_NIGHT_MODE_END,
    CONF_NIGHT_MODE_START,
    CONF_NIGHT_MODE_VOLUME,
    CONF_PERSONAS,
    CONF_PLAYBACK_TIMEOUT,
    CONF_RADIO_CHANNELS,
    CONF_SOUNDBAR_CAST,
    CONF_SOUNDBAR_CONTROL,
    CONF_START_TIMEOUT,
    DEFAULT_DIRECTOR_PROMPT,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_MUSIC_LIBRARY_PATH,
    DEFAULT_PERSONAS,
    DEFAULT_RADIO_CHANNELS,
    DOMAIN,
)


async def test_config_flow_clean_quick_setup_and_abort_duplicate(
    hass: HomeAssistant,
) -> None:
    """Verifiera att den avskalade startsidan skapar en komplett post direkt och stoppar dubbletter."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    result2 = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_MUSIC_LIBRARY_PATH: DEFAULT_MUSIC_LIBRARY_PATH,
            CONF_GEMINI_MODEL: DEFAULT_GEMINI_MODEL,
            CONF_CONFIGURE_ADVANCED: False,
        },
    )
    assert result2["type"] is FlowResultType.CREATE_ENTRY
    assert result2["title"] == "Sonos Assistant"
    data = result2["data"]
    assert data[CONF_DEFAULT_SPEAKER] is None
    assert data[CONF_GEMINI_API_KEY] == ""
    assert data[CONF_GEMINI_MODEL] == "gemini-4-hydrogen"
    assert data[CONF_DIRECTOR_PROMPT] == DEFAULT_DIRECTOR_PROMPT
    assert data[CONF_CONTEXT_ENTITIES] == []
    assert len(data[CONF_RADIO_CHANNELS]) == 5
    assert len(data[CONF_PERSONAS]) == 16

    # Dubblett ska avbrytas med already_configured
    dup_result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert dup_result["type"] is FlowResultType.ABORT
    assert dup_result["reason"] == "already_configured"


async def test_config_flow_extended_setup_menu_all_subpages(
    hass: HomeAssistant,
) -> None:
    """Verifiera flerstegsinstallationen när man väljer att öppna de fördjupade sidorna direkt."""
    res = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    menu = await hass.config_entries.flow.async_configure(
        res["flow_id"],
        user_input={
            CONF_DEFAULT_SPEAKER: "media_player.kok",
            CONF_SOUNDBAR_CONTROL: "media_player.q_series_soundbar_smartthings",
            CONF_SOUNDBAR_CAST: "media_player.q_series_soundbar_google_cast",
            CONF_MUSIC_LIBRARY_PATH: "media-source://media_source/local/music/",
            CONF_DEFAULT_TTS_ENTITY: "tts.google_translate_sv_se",
            CONF_CLOUD_TTS_ENTITY: "tts.google_cloud",
            CONF_MUTE_SWITCH_ENTITY: "switch.stor_ej",
            CONF_GEMINI_API_KEY: "test_secret_key",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_CONFIGURE_ADVANCED: True,
        },
    )
    assert menu["type"] is FlowResultType.MENU
    assert menu["step_id"] == "setup_menu"

    # 1. Fördjupad AI-kontext & Regissörsprompt under setup
    ai_form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "setup_ai_context"}
    )
    assert ai_form["type"] is FlowResultType.FORM
    ai_err = await hass.config_entries.flow.async_configure(
        ai_form["flow_id"],
        {
            CONF_DIRECTOR_PROMPT: "Var superkort!",
            CONF_CONTEXT_ENTITIES: [{"description": "   ", "entity_id": "sensor.ute"}],
        },
    )
    assert ai_err["errors"] == {CONF_CONTEXT_ENTITIES: "invalid_context_item"}

    menu = await hass.config_entries.flow.async_configure(
        ai_err["flow_id"],
        {
            CONF_DIRECTOR_PROMPT: "Var superkort och rolig!",
            CONF_CONTEXT_ENTITIES: [
                {"description": "Utetemperatur", "entity_id": "sensor.ute"},
                {"description": "Elpris", "entity_id": "sensor.elpris"},
            ],
        },
    )
    assert menu["type"] is FlowResultType.MENU

    # 2. Radiokanallista under setup
    radio_form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "setup_radio_list"}
    )
    radio_err = await hass.config_entries.flow.async_configure(
        radio_form["flow_id"], {CONF_RADIO_CHANNELS: []}
    )
    assert radio_err["errors"] == {CONF_RADIO_CHANNELS: "cannot_remove_last"}

    menu = await hass.config_entries.flow.async_configure(
        radio_err["flow_id"],
        {
            CONF_RADIO_CHANNELS: [
                *deepcopy(DEFAULT_RADIO_CHANNELS[:2]),
                {
                    "name": "Bandit Rock",
                    "media_content_type": "music",
                    "media_content_id": "aac://bandit",
                },
            ]
        },
    )
    assert menu["type"] is FlowResultType.MENU

    # 3. AI-karaktärer under setup
    persona_form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "setup_persona_list"}
    )
    persona_err = await hass.config_entries.flow.async_configure(
        persona_form["flow_id"], {CONF_PERSONAS: []}
    )
    assert persona_err["errors"] == {CONF_PERSONAS: "cannot_remove_last"}

    menu = await hass.config_entries.flow.async_configure(
        persona_err["flow_id"],
        {
            CONF_PERSONAS: [
                *deepcopy(DEFAULT_PERSONAS[:3]),
                {
                    "id": "pirat",
                    "voice": "sv-SE-Wavenet-C",
                    "gender": "male",
                    "pitch": -2.0,
                    "speed": 0.95,
                    "instruction": "Du är en sjörövare!",
                },
            ]
        },
    )
    assert menu["type"] is FlowResultType.MENU

    # 4. Försignal, Nattläge och Smarta tidsgränser under setup
    pb_form = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "setup_playback"}
    )
    menu = await hass.config_entries.flow.async_configure(
        pb_form["flow_id"],
        {
            CONF_CHIME_ENABLED: True,
            CONF_CHIME_MEDIA_ID: "media-source://media_source/local/pling.mp3",
            CONF_CHIME_MEDIA_TYPE: "music",
            CONF_NIGHT_MODE_ENABLED: True,
            CONF_NIGHT_MODE_START: "22:30:00",
            CONF_NIGHT_MODE_END: "06:30:00",
            CONF_NIGHT_MODE_VOLUME: 14,
            CONF_GEMINI_TIMEOUT: 7,
            CONF_START_TIMEOUT: 6,
            CONF_PLAYBACK_TIMEOUT: 45,
            CONF_CACHE_AI_TTS: True,
        },
    )
    assert menu["type"] is FlowResultType.MENU

    # 5. Slutför installationen
    finished = await hass.config_entries.flow.async_configure(
        menu["flow_id"], {"next_step_id": "setup_finish"}
    )
    assert finished["type"] is FlowResultType.CREATE_ENTRY
    saved = finished["data"]
    assert saved[CONF_DEFAULT_SPEAKER] == "media_player.kok"
    assert saved[CONF_MUTE_SWITCH_ENTITY] == "switch.stor_ej"
    assert saved[CONF_DIRECTOR_PROMPT] == "Var superkort och rolig!"
    assert len(saved[CONF_CONTEXT_ENTITIES]) == 2
    assert len(saved[CONF_RADIO_CHANNELS]) == 3
    assert len(saved[CONF_PERSONAS]) == 4
    assert saved[CONF_GEMINI_TIMEOUT] == 7.0
    assert saved[CONF_PLAYBACK_TIMEOUT] == 45.0
    assert saved[CONF_CACHE_AI_TTS] is True


async def test_options_flow_all_five_clean_subpages(hass: HomeAssistant) -> None:
    """Verifiera samtliga 5 undersidor i OptionsFlow inklusive listvalidering och återställningsrutor."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=DOMAIN,
        title="Sonos Assistant",
        data={
            CONF_DEFAULT_SPEAKER: "media_player.kok",
            CONF_MUSIC_LIBRARY_PATH: DEFAULT_MUSIC_LIBRARY_PATH,
            CONF_GEMINI_MODEL: DEFAULT_GEMINI_MODEL,
            CONF_DIRECTOR_PROMPT: DEFAULT_DIRECTOR_PROMPT,
            CONF_CONTEXT_ENTITIES: [],
            CONF_RADIO_CHANNELS: deepcopy(DEFAULT_RADIO_CHANNELS),
            CONF_PERSONAS: deepcopy(DEFAULT_PERSONAS),
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    # Sida 1: General (och rensa default_speaker)
    init1 = await hass.config_entries.options.async_init(entry.entry_id)
    assert init1["type"] is FlowResultType.MENU
    gen_form = await hass.config_entries.options.async_configure(
        init1["flow_id"], {"next_step_id": "general"}
    )
    gen_done = await hass.config_entries.options.async_configure(
        gen_form["flow_id"],
        {
            CONF_MUSIC_LIBRARY_PATH: "media-source://media_source/local/",
            CONF_MUTE_SWITCH_ENTITY: "switch.extern_stor_ej",
        },
    )
    assert gen_done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_DEFAULT_SPEAKER] is None
    assert entry.options[CONF_MUTE_SWITCH_ENTITY] == "switch.extern_stor_ej"

    # Sida 2: Gemini AI, Regissörsprompt och Kontext-entiteter (inkl. validering och reset av prompt)
    init2 = await hass.config_entries.options.async_init(entry.entry_id)
    ai_form = await hass.config_entries.options.async_configure(
        init2["flow_id"], {"next_step_id": "ai_context"}
    )
    ai_bad = await hass.config_entries.options.async_configure(
        ai_form["flow_id"],
        {
            CONF_GEMINI_API_KEY: "ny_nyckel",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_DIRECTOR_PROMPT: "Egen regissörsprompt!",
            CONF_CONTEXT_ENTITIES: [{"description": "", "entity_id": "sensor.ute"}],
        },
    )
    assert ai_bad["errors"] == {CONF_CONTEXT_ENTITIES: "invalid_context_item"}

    ai_ok = await hass.config_entries.options.async_configure(
        ai_bad["flow_id"],
        {
            CONF_GEMINI_API_KEY: "ny_nyckel",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_DIRECTOR_PROMPT: "Egen regissörsprompt!",
            CONF_CONTEXT_ENTITIES: [
                {"description": "Innetemp", "entity_id": "sensor.inne"},
                {"description": "Väder", "entity_id": "weather.hem"},
                {"description": "Ytterdörr", "entity_id": "binary_sensor.ytterdorr"},
            ],
        },
    )
    assert ai_ok["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_DIRECTOR_PROMPT] == "Egen regissörsprompt!"
    assert len(entry.options[CONF_CONTEXT_ENTITIES]) == 3

    # Testa kryssrutan för att återställa regissörsprompten till standard
    init2b = await hass.config_entries.options.async_init(entry.entry_id)
    ai_form2 = await hass.config_entries.options.async_configure(
        init2b["flow_id"], {"next_step_id": "ai_context"}
    )
    ai_rst = await hass.config_entries.options.async_configure(
        ai_form2["flow_id"],
        {
            CONF_GEMINI_API_KEY: "ny_nyckel",
            CONF_GEMINI_MODEL: "gemini-4-hydrogen",
            CONF_DIRECTOR_PROMPT: "Egen regissörsprompt!",
            CONF_RESET_DIRECTOR_PROMPT: True,
            CONF_CONTEXT_ENTITIES: entry.options[CONF_CONTEXT_ENTITIES],
        },
    )
    assert ai_rst["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_DIRECTOR_PROMPT] == DEFAULT_DIRECTOR_PROMPT

    # Sida 3: Radiokanaler i visuell lista (valideringsfel + spara egen lista + återställ alla 5)
    init3 = await hass.config_entries.options.async_init(entry.entry_id)
    r_form = await hass.config_entries.options.async_configure(
        init3["flow_id"], {"next_step_id": "radio_list"}
    )
    r_err1 = await hass.config_entries.options.async_configure(
        r_form["flow_id"], {CONF_RADIO_CHANNELS: []}
    )
    assert r_err1["errors"] == {CONF_RADIO_CHANNELS: "cannot_remove_last"}

    r_err2 = await hass.config_entries.options.async_configure(
        r_err1["flow_id"],
        {
            CONF_RADIO_CHANNELS: [
                {
                    "name": "",
                    "media_content_type": "music",
                    "media_content_id": "aac://1",
                }
            ]
        },
    )
    assert r_err2["errors"] == {CONF_RADIO_CHANNELS: "invalid_name"}

    r_err3 = await hass.config_entries.options.async_configure(
        r_err2["flow_id"],
        {
            CONF_RADIO_CHANNELS: [
                {"name": "P3", "media_content_type": "music", "media_content_id": ""}
            ]
        },
    )
    assert r_err3["errors"] == {CONF_RADIO_CHANNELS: "invalid_media_id"}

    r_err4 = await hass.config_entries.options.async_configure(
        r_err3["flow_id"],
        {
            CONF_RADIO_CHANNELS: [
                {
                    "name": "P3",
                    "media_content_type": "music",
                    "media_content_id": "aac://1",
                },
                {
                    "name": "p3",
                    "media_content_type": "music",
                    "media_content_id": "aac://2",
                },
            ]
        },
    )
    assert r_err4["errors"] == {CONF_RADIO_CHANNELS: "duplicate_item"}

    r_ok = await hass.config_entries.options.async_configure(
        r_err4["flow_id"],
        {
            CONF_RADIO_CHANNELS: [
                DEFAULT_RADIO_CHANNELS[0],
                {
                    "name": "SR P3",
                    "media_content_type": "music",
                    "media_content_id": "aac://p3",
                },
            ]
        },
    )
    assert r_ok["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert [c["name"] for c in entry.options[CONF_RADIO_CHANNELS]] == [
        "P4 Kronoberg",
        "SR P3",
    ]

    # Återställ de 5 standardkanalerna med reset_defaults=True
    init3b = await hass.config_entries.options.async_init(entry.entry_id)
    r_form2 = await hass.config_entries.options.async_configure(
        init3b["flow_id"], {"next_step_id": "radio_list"}
    )
    r_rst = await hass.config_entries.options.async_configure(
        r_form2["flow_id"],
        {
            CONF_RADIO_CHANNELS: entry.options[CONF_RADIO_CHANNELS],
            CONF_RESET_DEFAULTS: True,
        },
    )
    assert r_rst["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.options[CONF_RADIO_CHANNELS]) == 5

    # Sida 4: AI-karaktärer i visuell lista (valideringsfel + skapa/redigera/ta bort + återställ alla 16)
    init4 = await hass.config_entries.options.async_init(entry.entry_id)
    p_form = await hass.config_entries.options.async_configure(
        init4["flow_id"], {"next_step_id": "persona_list"}
    )
    p_err1 = await hass.config_entries.options.async_configure(
        p_form["flow_id"], {CONF_PERSONAS: []}
    )
    assert p_err1["errors"] == {CONF_PERSONAS: "cannot_remove_last"}

    p_err2 = await hass.config_entries.options.async_configure(
        p_err1["flow_id"],
        {
            CONF_PERSONAS: [
                {
                    "id": "random",
                    "voice": "sv-SE-Wavenet-A",
                    "gender": "female",
                    "pitch": 0.0,
                    "speed": 1.0,
                    "instruction": "Test",
                }
            ]
        },
    )
    assert p_err2["errors"] == {CONF_PERSONAS: "invalid_persona_id"}

    p_err3 = await hass.config_entries.options.async_configure(
        p_err2["flow_id"],
        {
            CONF_PERSONAS: [
                {
                    "id": "viking",
                    "voice": "sv-SE-Wavenet-D",
                    "gender": "male",
                    "pitch": -3.0,
                    "speed": 1.0,
                    "instruction": "   ",
                }
            ]
        },
    )
    assert p_err3["errors"] == {CONF_PERSONAS: "invalid_instruction"}

    p_err4 = await hass.config_entries.options.async_configure(
        p_err3["flow_id"],
        {
            CONF_PERSONAS: [
                {
                    "id": "viking",
                    "voice": "sv-SE-Wavenet-D",
                    "gender": "male",
                    "pitch": -3.0,
                    "speed": 1.0,
                    "instruction": "Ett",
                },
                {
                    "id": "VIKING",
                    "voice": "sv-SE-Wavenet-D",
                    "gender": "male",
                    "pitch": -3.0,
                    "speed": 1.0,
                    "instruction": "Två",
                },
            ]
        },
    )
    assert p_err4["errors"] == {CONF_PERSONAS: "duplicate_item"}

    p_ok = await hass.config_entries.options.async_configure(
        p_err4["flow_id"],
        {
            CONF_PERSONAS: [
                DEFAULT_PERSONAS[14],  # mario
                {
                    "id": "viking",
                    "voice": "sv-SE-Wavenet-D",
                    "gender": "male",
                    "pitch": -3.0,
                    "speed": 0.95,
                    "instruction": "Du är en nordisk viking vid namn Ragnar!",
                },
            ]
        },
    )
    assert p_ok["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert [p["id"] for p in entry.options[CONF_PERSONAS]] == ["mario", "viking"]

    # Återställ alla 16 standardkaraktärer
    init4b = await hass.config_entries.options.async_init(entry.entry_id)
    p_form2 = await hass.config_entries.options.async_configure(
        init4b["flow_id"], {"next_step_id": "persona_list"}
    )
    p_rst = await hass.config_entries.options.async_configure(
        p_form2["flow_id"],
        {
            CONF_PERSONAS: entry.options[CONF_PERSONAS],
            CONF_RESET_DEFAULTS: True,
        },
    )
    assert p_rst["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert len(entry.options[CONF_PERSONAS]) == 16

    # Sida 5: Försignal, Nattläge och Smarta tidsgränser
    init5 = await hass.config_entries.options.async_init(entry.entry_id)
    pb_form = await hass.config_entries.options.async_configure(
        init5["flow_id"], {"next_step_id": "playback"}
    )
    pb_done = await hass.config_entries.options.async_configure(
        pb_form["flow_id"],
        {
            CONF_CHIME_ENABLED: True,
            CONF_CHIME_MEDIA_ID: "media-source://media_source/local/pling.mp3",
            CONF_CHIME_MEDIA_TYPE: "music",
            CONF_NIGHT_MODE_ENABLED: True,
            CONF_NIGHT_MODE_START: "21:30:00",
            CONF_NIGHT_MODE_END: "06:30:00",
            CONF_NIGHT_MODE_VOLUME: 12,
            CONF_GEMINI_TIMEOUT: 9,
            CONF_START_TIMEOUT: 6,
            CONF_PLAYBACK_TIMEOUT: 50,
            CONF_CACHE_AI_TTS: False,
        },
    )
    assert pb_done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_CHIME_ENABLED] is True
    assert entry.options[CONF_NIGHT_MODE_VOLUME] == 12
    assert entry.options[CONF_GEMINI_TIMEOUT] == 9.0
    assert entry.options[CONF_PLAYBACK_TIMEOUT] == 50.0
