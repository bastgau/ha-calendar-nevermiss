"""Tests of the default texts: loading in the language of Home Assistant and the translation files."""

import logging
import re
from unittest.mock import AsyncMock, patch

from custom_components.calendar_nevermiss import i18n
from custom_components.calendar_nevermiss.const import (
    DEFAULT_TEXT_KEYS,
    DOMAIN,
    DURATION_PLACEHOLDER,
    MISSING_TEXT_FALLBACK,
    TEST_LABEL_KEYS,
    TK_MISSED,
    TK_TEST_EVENT_NAME,
    TK_TEST_LABEL_ALL_DAY_BEFORE,
    TK_TEST_LABEL_TIMED_AFTER,
    TK_TEST_LABEL_TIMED_BEFORE,
)
from custom_components.calendar_nevermiss.i18n import async_load_default_texts, async_load_sample_labels
from custom_components.calendar_nevermiss.models import DefaultTexts, SampleLabels
from custom_components.calendar_nevermiss.templates import MISSED_MARKERS, TemplateError, validate_template
import pytest

from homeassistant.core import HomeAssistant

from .helpers import load_common

# ``strings.json`` is asserted identical to ``en.json`` in test_translations.py, so only the two translations are looped.
TRANSLATIONS = ["en", "fr"]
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


async def _load(hass: HomeAssistant, language: str) -> DefaultTexts:
    """Load the default texts with Home Assistant set to a language."""
    hass.config.language = language
    return await async_load_default_texts(hass)


async def test_load_french(hass: HomeAssistant) -> None:
    """French Home Assistant gets the texts of ``fr.json``."""
    texts = await _load(hass, "fr")

    assert texts.reminder_start == load_common("fr")["default_reminder_start"]
    assert texts.missed == load_common("fr")["default_missed"]
    assert "L'événement" in texts.reminder_start


async def test_load_english(hass: HomeAssistant) -> None:
    """English Home Assistant gets the texts of ``en.json``."""
    texts = await _load(hass, "en")

    assert texts.reminder_start == load_common("en")["default_reminder_start"]
    assert texts.test_message == load_common("en")["test_notification_message"]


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


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_key_is_in_every_file(name: str) -> None:
    """``en.json`` and ``fr.json`` hold every default text key and every test-page word under ``common``, only those."""
    assert set(load_common(name)) == {*DEFAULT_TEXT_KEYS, *TEST_LABEL_KEYS}
    assert all(load_common(name)[key].strip() for key in DEFAULT_TEXT_KEYS)


@pytest.mark.parametrize("name", TRANSLATIONS)
@pytest.mark.parametrize("key", DEFAULT_TEXT_KEYS)
def test_default_texts_are_valid_templates(name: str, key: str) -> None:
    """Every default text is a valid template (``{missed_by}`` only in the missed text) with no ``'{``."""
    text = load_common(name)[key]

    if key == TK_MISSED:
        validate_template(text, MISSED_MARKERS)
    else:
        validate_template(text)
    assert "'{" not in text


def test_missed_text_needs_the_missed_markers() -> None:
    """The missed text uses ``{missed_by}``, which the ordinary markers refuse: the right set is checked above."""
    with pytest.raises(TemplateError, match="unknown_marker"):
        validate_template(load_common("en")[TK_MISSED])


@pytest.mark.parametrize("key", DEFAULT_TEXT_KEYS)
def test_placeholders_are_identical_in_fr_and_en(key: str) -> None:
    """A translation never loses or invents a placeholder."""
    assert sorted(PLACEHOLDER.findall(load_common("fr")[key])) == sorted(PLACEHOLDER.findall(load_common("en")[key]))


# --- the words of the "Test a reminder" page ---------------------------------------------------------------------------

LABEL_FIELDS = {
    "test_event_name": "event_name",
    "test_label_timed_before": "timed_before",
    "test_label_timed_start": "timed_start",
    "test_label_timed_after": "timed_after",
    "test_label_all_day_before": "all_day_before",
    "test_label_all_day_same_day": "all_day_same_day",
    "test_label_missed": "missed",
    "test_label_back": "back",
}
DURATION_KEYS = {TK_TEST_LABEL_TIMED_BEFORE, TK_TEST_LABEL_TIMED_AFTER, TK_TEST_LABEL_ALL_DAY_BEFORE}


async def _load_labels(hass: HomeAssistant, language: str) -> SampleLabels:
    """Load the test-page words with Home Assistant set to a language."""
    hass.config.language = language
    return await async_load_sample_labels(hass)


async def test_labels_in_french(hass: HomeAssistant) -> None:
    """French Home Assistant gets the words of ``fr.json``."""
    labels = await _load_labels(hass, "fr")

    for key, field in LABEL_FIELDS.items():
        assert getattr(labels, field) == load_common("fr")[key]
    assert labels.event_name == "Événement de test"


async def test_labels_in_english(hass: HomeAssistant) -> None:
    """English Home Assistant gets the words of ``en.json``."""
    labels = await _load_labels(hass, "en")

    for key, field in LABEL_FIELDS.items():
        assert getattr(labels, field) == load_common("en")[key]
    assert labels.event_name == "Test event"


async def test_labels_unknown_language_falls_back_on_english(hass: HomeAssistant) -> None:
    """A language without a translation file gets English."""
    assert await _load_labels(hass, "de") == await _load_labels(hass, "en")


async def test_labels_asks_for_the_common_category(hass: HomeAssistant) -> None:
    """The loader is asked for the ``common`` category in the language of Home Assistant."""
    hass.config.language = "fr"
    mock = AsyncMock(return_value={})

    with patch.object(i18n.translation, "async_get_translations", mock):
        await async_load_sample_labels(hass)

    mock.assert_awaited_once_with(hass, "fr", "common", [DOMAIN])


async def test_labels_missing_keys_are_the_key_and_warn_once_each(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A word absent from the translations is the key itself, with one warning per key."""
    flat = {f"component.{DOMAIN}.common.{key}": f"text {key}" for key in TEST_LABEL_KEYS}
    del flat[f"component.{DOMAIN}.common.{TK_TEST_EVENT_NAME}"]
    del flat[f"component.{DOMAIN}.common.test_label_back"]

    with (
        patch.object(i18n.translation, "async_get_translations", AsyncMock(return_value=flat)),
        caplog.at_level(logging.WARNING, logger=i18n.__name__),
    ):
        labels = await async_load_sample_labels(hass)

    assert labels.event_name == TK_TEST_EVENT_NAME
    assert labels.back == "test_label_back"
    assert labels.missed == "text test_label_missed"
    warnings = [record.getMessage() for record in caplog.records]
    assert len(warnings) == 2
    assert any(TK_TEST_EVENT_NAME in message for message in warnings)
    assert any("test_label_back" in message for message in warnings)


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_duration_is_in_exactly_three_labels(name: str) -> None:
    """``{duration}`` is in the before / after labels and nowhere else; no other placeholder in any word."""
    common = load_common(name)

    for key in TEST_LABEL_KEYS:
        found = PLACEHOLDER.findall(common[key])
        assert found == (["duration"] if key in DURATION_KEYS else []), key
        assert (DURATION_PLACEHOLDER in common[key]) == (key in DURATION_KEYS)


@pytest.mark.parametrize("key", TEST_LABEL_KEYS)
def test_label_placeholders_are_identical_in_fr_and_en(key: str) -> None:
    """A translated word never loses or invents a placeholder."""
    assert sorted(PLACEHOLDER.findall(load_common("fr")[key])) == sorted(PLACEHOLDER.findall(load_common("en")[key]))
