"""Tests of the default texts: loading in the language of Home Assistant and the translation files."""

import json
import logging
from pathlib import Path
import re
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.calendar_nevermiss import i18n
from custom_components.calendar_nevermiss.const import (
    DEFAULT_TEXT_KEYS,
    DOMAIN,
    MISSING_TEXT_FALLBACK,
    TK_MISSED,
)
from custom_components.calendar_nevermiss.i18n import async_load_default_texts
from custom_components.calendar_nevermiss.models import DefaultTexts
from custom_components.calendar_nevermiss.templates import MISSED_MARKERS, TemplateError, validate_template
import pytest

from homeassistant.core import HomeAssistant

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
FILES = {
    "strings": COMPONENT / "strings.json",
    "en": COMPONENT / "translations" / "en.json",
    "fr": COMPONENT / "translations" / "fr.json",
}
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")

TEXT_FIELDS = {
    "default_reminder_before": "reminder_before",
    "default_reminder_start": "reminder_start",
    "default_all_day_before": "all_day_before",
    "default_all_day_start": "all_day_start",
    "default_ongoing": "ongoing",
    "default_past": "past",
    "default_missed": "missed",
    "test_notification_title": "test_title",
    "test_notification_message": "test_message",
}


def _common(name: str) -> dict[str, str]:
    """Return the ``common`` section of one translation file."""
    return json.loads(FILES[name].read_text(encoding="utf-8"))["common"]


async def _load(hass: HomeAssistant, language: str) -> DefaultTexts:
    """Load the default texts with Home Assistant set to a language."""
    hass.config.language = language
    return await async_load_default_texts(hass)


async def test_load_french(hass: HomeAssistant) -> None:
    """French Home Assistant gets the texts of ``fr.json``."""
    texts = await _load(hass, "fr")

    assert texts.reminder_start == _common("fr")["default_reminder_start"]
    assert texts.missed == _common("fr")["default_missed"]
    assert "L'événement" in texts.reminder_start


async def test_load_english(hass: HomeAssistant) -> None:
    """English Home Assistant gets the texts of ``en.json``."""
    texts = await _load(hass, "en")

    assert texts.reminder_start == _common("en")["default_reminder_start"]
    assert texts.test_message == _common("en")["test_notification_message"]


async def test_load_unknown_language_falls_back_on_english(hass: HomeAssistant) -> None:
    """A language without a translation file gets English."""
    german = await _load(hass, "de")
    english = await _load(hass, "en")

    assert german == english


@pytest.mark.parametrize("language", ["fr", "en", "de"])
async def test_load_fills_every_field(hass: HomeAssistant, language: str, caplog: pytest.LogCaptureFixture) -> None:
    """No default text is the fallback, and nothing is logged, whatever the language."""
    with caplog.at_level(logging.WARNING, logger=i18n.__name__):
        texts = await _load(hass, language)

    for field in TEXT_FIELDS.values():
        assert getattr(texts, field) != MISSING_TEXT_FALLBACK
    assert not caplog.records


async def test_load_missing_keys_warn_once_each(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """A key absent from the translations gets the fallback text and one warning."""
    flat = {f"component.{DOMAIN}.common.{key}": f"text {key}" for key in DEFAULT_TEXT_KEYS if key != TK_MISSED}
    flat[f"component.{DOMAIN}.common.test_notification_title"] = "kept"
    del flat[f"component.{DOMAIN}.common.default_past"]

    with (
        patch.object(i18n.translation, "async_get_translations", AsyncMock(return_value=flat)),
        caplog.at_level(logging.WARNING, logger=i18n.__name__),
    ):
        texts = await async_load_default_texts(hass)

    assert texts.missed == MISSING_TEXT_FALLBACK
    assert texts.past == MISSING_TEXT_FALLBACK
    assert texts.test_title == "kept"
    assert texts.ongoing == "text default_ongoing"
    warnings = [record.getMessage() for record in caplog.records]
    assert len(warnings) == 2
    assert any("default_missed" in message for message in warnings)
    assert any("default_past" in message for message in warnings)


async def test_load_nothing_translated(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    """Without any translation every key warns once and every text is the fallback."""
    with (
        patch.object(i18n.translation, "async_get_translations", AsyncMock(return_value={})),
        caplog.at_level(logging.WARNING, logger=i18n.__name__),
    ):
        texts = await async_load_default_texts(hass)

    assert len(caplog.records) == len(DEFAULT_TEXT_KEYS)
    assert {getattr(texts, field) for field in TEXT_FIELDS.values()} == {MISSING_TEXT_FALLBACK}


async def test_load_asks_for_the_common_category(hass: HomeAssistant) -> None:
    """The loader is asked for the ``common`` category of this integration in the language of Home Assistant."""
    hass.config.language = "fr"
    mock = AsyncMock(return_value={})

    with patch.object(i18n.translation, "async_get_translations", mock):
        await async_load_default_texts(hass)

    mock.assert_awaited_once_with(hass, "fr", "common", [DOMAIN])


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_every_key_is_in_every_file(name: str) -> None:
    """``strings.json``, ``en.json`` and ``fr.json`` hold every default text key under ``common``, and only those."""
    assert set(_common(name)) == set(DEFAULT_TEXT_KEYS)
    assert all(_common(name)[key].strip() for key in DEFAULT_TEXT_KEYS)


def test_translation_keys_match_the_model_fields() -> None:
    """Each translation key maps to a ``DefaultTexts`` field, so no key goes unused."""
    assert set(TEXT_FIELDS) == set(DEFAULT_TEXT_KEYS)


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
@pytest.mark.parametrize("key", DEFAULT_TEXT_KEYS)
def test_default_texts_are_valid_templates(name: str, key: str) -> None:
    """Every default text is a valid template (``{missed_by}`` only in the missed text) with no ``'{``."""
    text = _common(name)[key]

    if key == TK_MISSED:
        validate_template(text, MISSED_MARKERS)
    else:
        validate_template(text)
    assert "'{" not in text


def test_missed_text_needs_the_missed_markers() -> None:
    """The missed text uses ``{missed_by}``, which the ordinary markers refuse: the right set is checked above."""
    with pytest.raises(TemplateError, match="unknown_marker"):
        validate_template(_common("en")[TK_MISSED])


@pytest.mark.parametrize("key", DEFAULT_TEXT_KEYS)
def test_placeholders_are_identical_in_fr_and_en(key: str) -> None:
    """A translation never loses or invents a placeholder."""
    assert sorted(PLACEHOLDER.findall(_common("fr")[key])) == sorted(PLACEHOLDER.findall(_common("en")[key]))


def test_files_are_json_objects() -> None:
    """Each file has ``common`` as a flat string mapping."""
    for path in FILES.values():
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(raw["common"], dict)
        assert all(isinstance(value, str) for value in raw["common"].values())
