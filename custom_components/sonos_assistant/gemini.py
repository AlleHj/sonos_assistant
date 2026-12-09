# Version: 2026-12-08 - Asynkron Google Gemini REST API-klient med dynamisk kontext och regissörsprompt
"""Asynkron klient för Google Gemini AI-omskrivning via Home Assistants aiohttp-session."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

import aiohttp
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CONTEXT_ENTITIES,
    CONF_DIRECTOR_PROMPT,
    CONF_GEMINI_API_KEY,
    CONF_GEMINI_MODEL,
    DEFAULT_DIRECTOR_PROMPT,
    DEFAULT_GEMINI_MODEL,
    DEFAULT_GEMINI_TIMEOUT,
    LEGACY_GEMINI_MODELS,
    PersonaDict,
)

_LOGGER = logging.getLogger(__name__)

_SWEDISH_WEEKDAYS: tuple[str, ...] = (
    "Måndag",
    "Tisdag",
    "Onsdag",
    "Torsdag",
    "Fredag",
    "Lördag",
    "Söndag",
)

_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/models"


def _format_context_entity_value(
    hass: HomeAssistant, description: str, entity_id: str
) -> str | None:
    """Läs ut och formatera tillståndet för en valfri kontext-entitet med dess beskrivning."""
    cleaned_id = entity_id.strip()
    if not cleaned_id:
        return None
    state_obj = hass.states.get(cleaned_id)
    if state_obj is None or state_obj.state in (STATE_UNAVAILABLE, STATE_UNKNOWN, ""):
        return None

    label = (
        description.strip()
        or str(state_obj.attributes.get("friendly_name") or "").strip()
        or cleaned_id
    )

    # Om entiteten är en väderentitet med temperaturattribut inkluderas även gradtalet
    if cleaned_id.startswith("weather."):
        weather_temp = state_obj.attributes.get("temperature")
        if weather_temp is not None:
            return f"{label}: {state_obj.state} ({weather_temp}C)"
        return f"{label}: {state_obj.state}"

    unit = str(state_obj.attributes.get("unit_of_measurement") or "").strip()
    val_str = f"{state_obj.state} {unit}".strip()
    return f"{label}: {val_str}"


def build_context_summary(hass: HomeAssistant, config: Mapping[str, Any]) -> str:
    """Samla in tid, veckodag, datum samt alla användardefinierade kontext-entiteter."""
    now = dt_util.now()
    time_str = now.strftime("%H:%M")
    date_str = now.strftime("%Y-%m-%d")
    weekday = _SWEDISH_WEEKDAYS[now.weekday()]

    parts: list[str] = [f"Tid {time_str}, {weekday}, {date_str}."]

    raw_entities = config.get(CONF_CONTEXT_ENTITIES)
    if isinstance(raw_entities, list):
        entity_items: list[str] = []
        for item in raw_entities:
            if not isinstance(item, Mapping):
                continue
            desc = str(item.get("description") or "")
            ent_id = str(item.get("entity_id") or "")
            formatted = _format_context_entity_value(hass, desc, ent_id)
            if formatted:
                entity_items.append(formatted)
        if entity_items:
            parts.append("; ".join(entity_items) + ".")

    return " ".join(parts)


def build_gemini_prompt(
    event_message: str,
    persona: PersonaDict,
    context_summary: str,
    director_prompt: str | None = None,
) -> str:
    """Bygg den slutliga prompten genom att kombinera regissörsprompt, karaktär, händelse och kontext."""
    raw_director = (director_prompt or "").strip() or DEFAULT_DIRECTOR_PROMPT

    # Stöd valfria platshållare om användaren vill styra exakt placering i regissörsprompten
    has_custom_placeholders = any(
        token in raw_director
        for token in ("{instruction}", "{event_message}", "{context}")
    )
    if has_custom_placeholders:
        rendered = (
            raw_director.replace("{instruction}", persona["instruction"])
            .replace("{event_message}", event_message)
            .replace("{context}", context_summary)
        )
        if "{event_message}" not in raw_director:
            rendered += f"\n--- HÄNDELSE: '{event_message}'"
        return rendered

    return (
        f"{raw_director}\n"
        f"--- KARAKTÄR: {persona['instruction']}\n"
        f"--- HÄNDELSE: '{event_message}'\n"
        f"--- DATA: {context_summary}"
    )


def sanitize_spoken_text(raw_text: str) -> str:
    """Rensa bort scenanvisningar och markdown-tecken så att TTS läser texten naturligt."""
    return raw_text.replace("*", "").replace("(", "").replace(")", "").strip()


async def async_generate_ai_message(
    hass: HomeAssistant,
    config: Mapping[str, Any],
    event_message: str,
    persona: PersonaDict,
    timeout_seconds: float = DEFAULT_GEMINI_TIMEOUT,
) -> str:
    """Anropa Google Gemini asynkront och returnera omskriven text eller originalmeddelandet vid fel."""
    api_key = str(config.get(CONF_GEMINI_API_KEY) or "").strip()
    if not api_key:
        _LOGGER.debug(
            "Ingen Gemini API-nyckel konfigurerad; använder originalmeddelandet direkt."
        )
        return event_message

    model = str(config.get(CONF_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL).strip()
    if not model or model in LEGACY_GEMINI_MODELS:
        model = DEFAULT_GEMINI_MODEL

    context_summary = build_context_summary(hass, config)
    director_prompt = str(config.get(CONF_DIRECTOR_PROMPT) or "").strip() or None
    prompt_text = build_gemini_prompt(
        event_message,
        persona,
        context_summary,
        director_prompt=director_prompt,
    )

    # Skicka API-nyckeln i headern x-goog-api-key så att den aldrig hamnar i URL-loggar
    url = f"{_GEMINI_BASE_URL}/{model}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    payload: dict[str, Any] = {
        "contents": [{"parts": [{"text": prompt_text}]}],
    }
    # Sätt thinkingLevel till LOW för Gemini 4 för minimal svarstid före TTS och lägsta tokenkostnad
    if model.startswith("gemini-4"):
        payload["generationConfig"] = {
            "thinkingConfig": {
                "thinkingLevel": "LOW",
            }
        }

    session = async_get_clientsession(hass)

    try:
        async with (
            asyncio.timeout(timeout_seconds),
            session.post(url, headers=headers, json=payload) as response,
        ):
            if response.status != 200:
                error_body = await response.text()
                _LOGGER.warning(
                    "Gemini API svarade med HTTP %s för personlighet %s: %s",
                    response.status,
                    persona["id"],
                    error_body[:200],
                )
                return event_message

            result: dict[str, Any] = await response.json()
    except TimeoutError:
        _LOGGER.warning(
            "Timeout vid anrop till Gemini API (%s s); faller tillbaka till originaltext.",
            timeout_seconds,
        )
        return event_message
    except (aiohttp.ClientError, ValueError) as err:
        _LOGGER.warning(
            "Nätverks- eller tolkningsfel vid anrop till Gemini API (%s); använder originaltext.",
            err,
        )
        return event_message

    # Plocka ut textsvaret defensivt ur kandidatslistan och hoppa över eventuella thought-delar
    try:
        candidates = result.get("candidates", [])
        parts = candidates[0]["content"]["parts"]
        text_parts = [
            str(part["text"])
            for part in parts
            if isinstance(part, dict) and not part.get("thought") and "text" in part
        ]
        if text_parts:
            cleaned = sanitize_spoken_text(" ".join(text_parts))
            if cleaned:
                return cleaned
    except (IndexError, KeyError, TypeError):
        _LOGGER.warning(
            "Gemini API returnerade oväntat svarsformat för %s; använder originaltext.",
            persona["id"],
        )

    return event_message
