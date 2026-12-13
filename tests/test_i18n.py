"""Tests of the default texts and the words of the test page: loading in the language of Home Assistant, and the files."""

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
    TK_TEST_LABEL_ALL_DAY_BEFORE,
    TK_TEST_LABEL_TIMED_AFTER,
    TK_TEST_LABEL_TIMED_BEFORE,
)
from custom_components.calendar_nevermiss.i18n import async_load_default_texts, async_load_sample_labels
from custom_components.calendar_nevermiss.templates import KNOWN_MARKERS, MISSED_MARKERS, validate_template
import pytest

from homeassistant.core import HomeAssistant

from .helpers import load_common

# ``strings.json`` is asserted identical to ``en.json`` in test_translations.py, so only the two translations are looped.
TRANSLATIONS = ["en", "fr"]
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
DURATION_KEYS = {TK_TEST_LABEL_TIMED_BEFORE, TK_TEST_LABEL_TIMED_AFTER, TK_TEST_LABEL_ALL_DAY_BEFORE}
# The translation key of each field of the loaded dataclasses.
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
# Both loaders: the loader, its translation keys by field, and the value of a field whose key is not translated.
LOADERS = [
    pytest.param(async_load_default_texts, TEXT_FIELDS, lambda key: MISSING_TEXT_FALLBACK, id="default_texts"),
    pytest.param(async_load_sample_labels, LABEL_FIELDS, lambda key: key, id="sample_labels"),
]


@pytest.mark.parametrize(("loader", "fields", "missing"), LOADERS)
@pytest.mark.parametrize("language", ["en", "fr", "de"])
async def test_load_gives_the_texts_of_the_language_with_english_as_fallback(
    hass: HomeAssistant,
    caplog: pytest.LogCaptureFixture,
    loader: object,
    fields: dict[str, str],
    missing: object,
    language: str,
) -> None:
    """Each field is the text of the file of the language of Home Assistant (English for an unknown one); nothing is logged."""
    hass.config.language = language
    expected = load_common("en" if language == "de" else language)

    with caplog.at_level(logging.WARNING, logger=i18n.__name__):
        loaded = await loader(hass)  # type: ignore[operator]

    for key, field in fields.items():
        assert getattr(loaded, field) == expected[key], key
    assert not [record for record in caplog.records if record.name == i18n.__name__]


@pytest.mark.parametrize(("loader", "fields", "missing"), LOADERS)
async def test_load_missing_keys_warn_once_each_and_the_category_is_asked_once(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture, loader: object, fields: dict[str, str], missing: object
) -> None:
    """A key absent from the translations gets its fallback and one warning; ``common`` is asked in the language of HA."""
    hass.config.language = "fr"
    absent = list(fields)[:2]
    flat = {f"component.{DOMAIN}.common.{key}": f"text {key}" for key in fields if key not in absent}
    mock = AsyncMock(return_value=flat)

    with (
        patch.object(i18n.translation, "async_get_translations", mock),
        caplog.at_level(logging.WARNING, logger=i18n.__name__),
    ):
        loaded = await loader(hass)  # type: ignore[operator]

    mock.assert_awaited_once_with(hass, "fr", "common", [DOMAIN])
    for key in absent:
        assert getattr(loaded, fields[key]) == missing(key)  # type: ignore[operator]
    assert getattr(loaded, fields[list(fields)[2]]) == f"text {list(fields)[2]}"
    warnings = [record.getMessage() for record in caplog.records if record.name == i18n.__name__]
    assert len(warnings) == len(absent)
    assert all(any(key in message for message in warnings) for key in absent)


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_the_files_hold_every_text_and_every_default_text_is_a_valid_template(name: str) -> None:
    """``common`` holds exactly the default texts and the test-page words; the texts are valid templates."""
    common = load_common(name)

    assert set(common) == {*DEFAULT_TEXT_KEYS, *TEST_LABEL_KEYS}
    assert all(common[key].strip() for key in (*DEFAULT_TEXT_KEYS, *TEST_LABEL_KEYS))
    for key in DEFAULT_TEXT_KEYS:
        validate_template(common[key], MISSED_MARKERS if key == TK_MISSED else KNOWN_MARKERS)


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_duration_is_in_exactly_three_labels(name: str) -> None:
    """``{duration}`` is in the before / after labels and nowhere else; no other placeholder in any word."""
    common = load_common(name)

    for key in TEST_LABEL_KEYS:
        assert PLACEHOLDER.findall(common[key]) == (["duration"] if key in DURATION_KEYS else []), key
        assert (DURATION_PLACEHOLDER in common[key]) == (key in DURATION_KEYS)
