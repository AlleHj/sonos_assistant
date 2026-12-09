# Version: 2026-12-08 - Enhetstester för Delmål 1: konstanter, manifest och språkfiler
"""Tester för grundskelett, förinlagda data, manifest och språkfiler i Sonos Assistant."""

from __future__ import annotations

import json
from pathlib import Path

from custom_components.sonos_assistant.const import (
    DEFAULT_GEMINI_MODEL,
    DEFAULT_MUSIC_LIBRARY_PATH,
    DEFAULT_PERSONAS,
    DEFAULT_RADIO_CHANNELS,
    DOMAIN,
    GEMINI_MODEL_OPTIONS,
    PLATFORMS,
)

COMPONENT_DIR = (
    Path(__file__).resolve().parents[1] / "custom_components" / "sonos_assistant"
)


def _collect_keys(data: object, prefix: str = "") -> set[str]:
    """Samla rekursivt in alla nyckelvägar i en JSON-struktur."""
    keys: set[str] = set()
    if isinstance(data, dict):
        for key, value in data.items():
            full_key = f"{prefix}.{key}" if prefix else str(key)
            keys.add(full_key)
            keys |= _collect_keys(value, full_key)
    return keys


def test_domain_and_defaults() -> None:
    """Verifiera domännamn, plattformar och att enbart gemini-4-hydrogen ligger i modellistan."""
    assert DOMAIN == "sonos_assistant"
    assert DEFAULT_GEMINI_MODEL == "gemini-4-hydrogen"
    assert GEMINI_MODEL_OPTIONS == ["gemini-4-hydrogen"]
    assert DEFAULT_MUSIC_LIBRARY_PATH == "x-file-cifs://192.168.1.187/Music/"
    assert len(PLATFORMS) == 5


def test_preloaded_radio_channels_match_legacy() -> None:
    """Verifiera att samtliga 5 förinlagda radiokanaler från sonos.py finns med."""
    assert len(DEFAULT_RADIO_CHANNELS) == 5
    names = [ch["name"] for ch in DEFAULT_RADIO_CHANNELS]
    assert names == [
        "P4 Kronoberg",
        "RIX FM",
        "Lugna Favoriter",
        "Dansbandskanalen",
        "NRJ Sverige",
    ]
    for channel in DEFAULT_RADIO_CHANNELS:
        assert channel["media_content_type"] == "music"
        assert channel["media_content_id"]


def test_preloaded_personas_match_legacy_and_no_api_key_leaked() -> None:
    """Verifiera att alla 16 AI-personligheter finns och att ingen API-nyckel hårdkodats."""
    assert len(DEFAULT_PERSONAS) == 16
    expected_ids = {
        "trend_nisse",
        "konspiration",
        "mellanchef",
        "fyllegubbe",
        "otrevlig",
        "nervos",
        "gangster",
        "influencer",
        "filosof",
        "sportkommentator",
        "teknisk_support",
        "militarbefal",
        "förvirrad_pensionär",
        "säljare",
        "mario",
        "poet",
    }
    actual_ids = {persona["id"] for persona in DEFAULT_PERSONAS}
    assert actual_ids == expected_ids

    for persona in DEFAULT_PERSONAS:
        assert persona["voice"].startswith("sv-SE-")
        assert persona["gender"] in {"male", "female"}
        assert isinstance(persona["pitch"], float)
        assert isinstance(persona["speed"], float)
        assert len(persona["instruction"].strip()) > 20

    # Kontrollera att ingen Google API-nyckel (AIza...) förekommer i källkoden
    for py_file in COMPONENT_DIR.rglob("*.py"):
        assert "AIza" not in py_file.read_text(encoding="utf-8")


def test_manifest_and_translations_synchronized() -> None:
    """Verifiera att manifest.json saknar förbjudna fält och att språkfilerna är synkade."""
    manifest = json.loads((COMPONENT_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["domain"] == "sonos_assistant"
    assert manifest["config_flow"] is True
    assert manifest["requirements"] == []
    assert "categories" not in manifest

    strings = json.loads((COMPONENT_DIR / "strings.json").read_text(encoding="utf-8"))
    en_trans = json.loads(
        (COMPONENT_DIR / "translations" / "en.json").read_text(encoding="utf-8")
    )
    sv_trans = json.loads(
        (COMPONENT_DIR / "translations" / "sv.json").read_text(encoding="utf-8")
    )

    strings_keys = _collect_keys(strings)
    assert strings_keys == _collect_keys(en_trans)
    assert strings_keys == _collect_keys(sv_trans)
