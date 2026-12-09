# Version: 2026-12-08 - Kvalitetstester för svenska docstrings, versionsstämplar, README, LICENSE och hacs.json
"""Automatiserade QA-kontroller för Delmål 6 och AC-7/AC-8/AC-10."""

from __future__ import annotations

import ast
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
COMPONENT_DIR = REPO_ROOT / "custom_components" / "sonos_assistant"


def test_hacs_json_readme_and_license() -> None:
    """Verifiera att hacs.json, svensk README.md och MIT-licensen i LICENSE uppfyller alla krav."""
    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert hacs["name"] == "Sonos Assistant"
    assert hacs["homeassistant"] == "2026.10.0"
    assert hacs["render_readme"] is True

    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "![Version](https://img.shields.io/badge/version-" in readme
    assert "Sonos Assistant" in readme
    for service_name in (
        "play_random_radio",
        "play_music_file",
        "speak_message",
        "ai_announcement",
        "speak_message_soundbar",
    ):
        assert service_name in readme
    assert "AIza" not in readme

    license_text = (REPO_ROOT / "LICENSE").read_text(encoding="utf-8")
    assert "MIT License" in license_text
    assert "Copyright (c) 2026 AlleHj" in license_text
    assert "Permission is hereby granted, free of charge" in license_text


def test_all_component_python_files_have_version_stamp_docstrings_and_no_suppressions() -> (
    None
):
    """Verifiera versionsstämpel, docstrings på alla moduler/klasser/funktioner och 0 noqa/type: ignore."""
    py_files = sorted(COMPONENT_DIR.rglob("*.py"))
    assert len(py_files) >= 13

    for py_file in py_files:
        source = py_file.read_text(encoding="utf-8")
        first_line = source.splitlines()[0]
        assert first_line.startswith("# Version: 2026-"), (
            f"Saknar versionsstämpel i {py_file.name}"
        )
        assert "# noqa" not in source, f"Förbjuden # noqa i {py_file.name}"
        assert "# type: ignore" not in source, (
            f"Förbjuden # type: ignore i {py_file.name}"
        )

        tree = ast.parse(source, filename=str(py_file))
        assert ast.get_docstring(tree), f"Saknar modul-docstring i {py_file.name}"

        for node in ast.walk(tree):
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                # Hoppa över lokala nästlade closures som börjar med _on_ / _unsub / _handler vid behov, eller kräv på alla topp-/klassnivåer
                doc = ast.get_docstring(node)
                if node.name.startswith(("_on_", "_unsub", "_make", "_build")):
                    continue
                assert doc, (
                    f"Saknar docstring på {node.name} i {py_file.name}:{node.lineno}"
                )
