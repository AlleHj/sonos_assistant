# Version: 2026-12-08 - Pytest-konfiguration, miljöbrygga och nolltolerans mot deprecations
"""Gemensamma pytest-fixturer och varningskontroller för Sonos Assistant."""

from __future__ import annotations

import importlib.util
import logging
from collections.abc import Generator

import pytest

if importlib.util.find_spec("pytest_homeassistant_custom_component") is not None:

    @pytest.fixture(autouse=True)
    def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
        """Aktivera laddning av custom_components automatiskt i testerna."""
        _ = enable_custom_integrations
elif importlib.util.find_spec("pytest_homeassistant") is not None:
    pytest_plugins = "pytest_homeassistant"


def pytest_configure(config: pytest.Config) -> None:
    """Registrera egna markörer och riktade tredjepartsfilter utan att röra pytest.ini."""
    config.addinivalue_line(
        "markers",
        "allow_error_logs: Tillåt förväntade ERROR-loggar i negativa felhanteringstester.",
    )
    # Tysta eventuella tredjepartsvarningar internt i Python 3.14 / site-packages (aldrig i egen kod)
    config.addinivalue_line(
        "filterwarnings",
        "ignore::DeprecationWarning:aiohttp\\..*",
    )
    config.addinivalue_line(
        "filterwarnings",
        "ignore::DeprecationWarning:probatio\\..*",
    )


@pytest.fixture(autouse=True)
def verify_no_deprecations_or_unexpected_errors(
    request: pytest.FixtureRequest,
    caplog: pytest.LogCaptureFixture,
) -> Generator[None]:
    """Fäll testet om Home Assistant loggar utfasningsvarningar eller oväntade ERROR-poster."""
    yield

    allow_errors = request.node.get_closest_marker("allow_error_logs") is not None

    for record in caplog.get_records("call"):
        msg = record.getMessage()
        msg_lower = msg.lower()

        if "detected that custom integration" in msg_lower:
            pytest.fail(f"Home Assistant rapporterade utfasat beteende: {msg}")

        if "deprecated" in msg_lower and (
            "sonos_assistant" in msg_lower or "custom_components" in record.name
        ):
            pytest.fail(f"Utfasningsvarning loggades av integrationen: {msg}")

        if not allow_errors and record.levelno >= logging.ERROR:
            pytest.fail(f"Oväntad ERROR-logg under test ({record.name}): {msg}")
