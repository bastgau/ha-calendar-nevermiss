"""Checks of the translation files: the same keys everywhere, the same placeholders, and the rules of the formats."""

import json
from pathlib import Path
import re
from typing import Any

from custom_components.calendar_nevermiss import validation
from custom_components.calendar_nevermiss.const import (
    DOMAIN,
    ISSUE_UNSUPPORTED_STORAGE,
    ITEM_DAYS,
    ITEM_OFFSET,
    ITEM_TEXT,
    SERVICE_CLEAR_QUEUE,
    SERVICE_RESEND,
    SERVICE_RUN_NOW,
    SERVICE_TEST_NOTIFICATION,
    KindMode,
)
from custom_components.calendar_nevermiss.sensor import SENSORS
import pytest
import yaml

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
FILES = {
    "strings": COMPONENT / "strings.json",
    "en": COMPONENT / "translations" / "en.json",
    "fr": COMPONENT / "translations" / "fr.json",
}
SERVICES_YAML = COMPONENT / "services.yaml"
ACTIONS = (SERVICE_RUN_NOW, SERVICE_RESEND, SERVICE_CLEAR_QUEUE, SERVICE_TEST_NOTIFICATION)
# The exceptions raised by the integration, and the placeholders each message is filled with.
EXCEPTIONS = {
    "entry_not_found": {"entry_id"},
    "entry_not_loaded": {"title"},
    "nothing_to_resend": set(),
    "storage_unreadable": {"storage_key"},
    "unsupported_storage_version": {"storage_key"},
}
ENTITY_NAMES = {
    "sensor": {"pending", "last_error", "last_success"},
    "binary_sensor": {"send_problem"},
}
# The forms of the options flow, and the fields each one shows (the form field names are the stored keys).
OPTIONS_STEPS = {
    "init": {
        "recipients",
        "fallback_recipients",
        "expiry_minutes",
        "missed_enabled",
        "missed_expiry_minutes",
        "group",
        "catch_up",
    },
    "reminders": {"timed_mode", "timed_ignored_log", "reminders"},
    "all_day": {"all_day_mode", "all_day_ignored_log", "all_day_time", "all_day_reminders"},
    "texts": {"title_text", "ongoing_text", "past_text", "missed_text"},
}
# The two reminder lists (object selectors): the key of the field, which is also its translation key, and the fields of
# one item (the duration, then the text).
REMINDER_SELECTORS = {"reminders": (ITEM_OFFSET, ITEM_TEXT), "all_day_reminders": (ITEM_DAYS, ITEM_TEXT)}
# The only error code of the options flow that does not come from validation.py.
FLOW_ERRORS = {"unknown_service"}
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
# Sections whose strings are shown by Home Assistant: their placeholders are filled by the integration.
SHOWN_SECTIONS = ("config", "options", "exceptions", "issues")


def _load(name: str) -> dict[str, Any]:
    """Return the content of one translation file."""
    return json.loads(FILES[name].read_text(encoding="utf-8"))


def _flatten(node: Any, prefix: str = "") -> dict[str, str]:
    """Return the strings of a translation tree, by dotted path."""
    if isinstance(node, dict):
        flat: dict[str, str] = {}
        for key, value in node.items():
            flat.update(_flatten(value, f"{prefix}.{key}" if prefix else key))
        return flat
    assert isinstance(node, str), f"{prefix} is not a string"
    return {prefix: node}


def _placeholders(text: str) -> frozenset[str]:
    """Return the names between braces in a text."""
    return frozenset(PLACEHOLDER.findall(text))


@pytest.mark.parametrize("name", ["strings", "fr"])
def test_every_file_has_the_keys_of_english(name: str) -> None:
    """The three files hold exactly the same keys."""
    english = set(_flatten(_load("en")))

    other = set(_flatten(_load(name)))

    assert other - english == set()
    assert english - other == set()


def test_strings_json_is_the_english_file() -> None:
    """``strings.json`` is the source of the English translation, so the two are identical."""
    assert _load("strings") == _load("en")


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_issue_of_the_newer_store_has_its_placeholders_and_no_description(name: str) -> None:
    """The issue has no top-level description (its fix flow shows one) and its placeholders are fixed."""
    issue = _load(name)["issues"][ISSUE_UNSUPPORTED_STORAGE]

    assert "description" not in issue
    assert _placeholders(issue["title"]) == {"title"}
    assert _placeholders(issue["fix_flow"]["step"]["confirm"]["description"]) == {"title", "storage_key"}
    assert set(issue["fix_flow"]["abort"]) == {"entry_not_found", "not_in_error"}


def test_issue_placeholders_are_the_same_in_the_three_files() -> None:
    """Each string of the issue uses the same placeholders in every file."""
    flat = {name: _flatten(_load(name)["issues"][ISSUE_UNSUPPORTED_STORAGE]) for name in FILES}

    for path, text in flat["en"].items():
        for name in ("strings", "fr"):
            assert _placeholders(flat[name][path]) == _placeholders(text), f"{name}: {path}"


@pytest.mark.parametrize("section", SHOWN_SECTIONS)
def test_french_strings_use_the_placeholders_of_the_english_ones(section: str) -> None:
    """A translated message keeps the placeholders of the original, or Home Assistant cannot fill it."""
    english = _flatten(_load("en")[section])
    french = _flatten(_load("fr")[section])

    for path, text in english.items():
        assert _placeholders(french[path]) == _placeholders(text), f"{section}.{path}"


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_no_value_has_a_quote_before_a_brace(name: str) -> None:
    """``'{`` starts a quoted section in the message format of Home Assistant, which would swallow the placeholder."""
    offenders = {path: text for path, text in _flatten(_load(name)).items() if "'{" in text or "}'" in text}

    assert offenders == {}


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_every_brace_belongs_to_a_well_formed_placeholder(name: str) -> None:
    """No value has a stray or doubled brace: each one opens or closes a ``{name}`` of letters and underscores."""
    for path, text in _flatten(_load(name)).items():
        stripped = re.sub(r"\{[a-z_]+\}", "", text)
        assert "{" not in stripped
        assert "}" not in stripped, path


# --- entities, actions and exceptions ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_every_entity_has_a_name(name: str) -> None:
    """Each entity is named from its translation key, in every file, with a non-empty name and nothing else."""
    entities = _load(name)["entity"]

    assert {platform: set(keys) for platform, keys in entities.items()} == ENTITY_NAMES
    for platform, keys in entities.items():
        for key, translated in keys.items():
            assert set(translated) == {"name"}, f"{platform}.{key}"
            assert translated["name"].strip(), f"{platform}.{key}"


def test_entity_keys_are_the_translation_keys_of_the_code() -> None:
    """The keys the sensors are built with are the ones that are translated."""
    assert {description.translation_key for description in SENSORS} == ENTITY_NAMES["sensor"]
    assert {description.key for description in SENSORS} == ENTITY_NAMES["sensor"]


def test_services_yaml_describes_the_four_actions() -> None:
    """``services.yaml`` holds exactly the four actions of the integration."""
    declared = yaml.safe_load(SERVICES_YAML.read_text(encoding="utf-8"))

    assert set(declared) == set(ACTIONS)


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_every_action_and_field_of_services_yaml_is_translated(name: str) -> None:
    """Each action has a name and a description, each of its fields too; no translated field is left over."""
    declared = yaml.safe_load(SERVICES_YAML.read_text(encoding="utf-8"))
    translated = _load(name)["services"]

    assert set(translated) == set(declared)
    for action, definition in declared.items():
        assert translated[action]["name"].strip(), action
        assert translated[action]["description"].strip(), action
        fields = translated[action]["fields"]
        assert set(fields) == set(definition["fields"]), action
        for field, texts in fields.items():
            assert texts["name"].strip(), f"{action}.{field}"
            assert texts["description"].strip(), f"{action}.{field}"
            assert set(texts) == {"name", "description"}, f"{action}.{field}"


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_exceptions_exist_with_their_placeholders(name: str) -> None:
    """Every exception of the integration has a message that uses exactly the placeholders the code fills in."""
    exceptions = _load(name)["exceptions"]

    assert set(exceptions) == set(EXCEPTIONS)
    for key, placeholders in EXCEPTIONS.items():
        assert set(exceptions[key]) == {"message"}, key
        assert _placeholders(exceptions[key]["message"]) == placeholders, f"{name}: {key}"


def test_every_translation_key_raised_by_the_code_exists() -> None:
    """A ``translation_key`` written in a module is a key of the exceptions, issues or sensors of the translations."""
    english = _load("en")
    keys: set[str] = set()
    for module in COMPONENT.glob("*.py"):
        keys.update(re.findall(r'translation_key="([a-z_]+)"', module.read_text(encoding="utf-8")))

    known = set(english["exceptions"]) | set(english["issues"]) | ENTITY_NAMES["sensor"]
    assert keys - known == set()
    assert {
        "entry_not_found",
        "entry_not_loaded",
        "nothing_to_resend",
        "storage_unreadable",
        "unsupported_storage_version",
    } <= keys


# --- the options flow -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_options_steps_are_the_four_forms_with_their_fields(name: str) -> None:
    """The options flow has exactly the forms init, reminders, all_day and texts, each labelled field by field."""
    steps = _load(name)["options"]["step"]

    assert set(steps) == set(OPTIONS_STEPS)
    for step, fields in OPTIONS_STEPS.items():
        assert steps[step]["title"].strip(), step
        assert steps[step]["description"].strip(), step
        assert set(steps[step]["data"]) == fields, step
        assert set(steps[step]["data_description"]) == fields, step
        for field in fields:
            assert steps[step]["data"][field].strip(), f"{step}.{field}"
            assert steps[step]["data_description"][field].strip(), f"{step}.{field}"


def test_options_step_titles_in_english() -> None:
    """The two reminder pages are titled for their kind of events."""
    steps = _load("en")["options"]["step"]

    assert steps["reminders"]["title"] == "Reminders - Timed events"
    assert steps["all_day"]["title"] == "Reminders - All-day events"


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_the_all_day_time_is_on_the_all_day_page_only(name: str) -> None:
    """The time of the all-day reminders moved from the timed page to the all-day page."""
    steps = _load(name)["options"]["step"]

    assert "all_day_time" in steps["all_day"]["data"]
    assert "all_day_time" not in steps["reminders"]["data"]


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_the_former_hour_keys_are_gone(name: str) -> None:
    """No string is left under the former expiry keys, in the forms or anywhere else."""
    flat = _flatten(_load(name))

    assert [path for path in flat if "expiry_hours" in path] == []
    assert [path for path in flat if path.endswith((".expiry_minutes", ".missed_expiry_minutes"))] != []


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_option_steps_that_take_markers_say_so(name: str) -> None:
    """The three forms that take texts show the list of markers; the others do not use the placeholder."""
    steps = _load(name)["options"]["step"]

    for step in ("reminders", "all_day", "texts"):
        assert "markers" in _placeholders(steps[step]["description"]), step
    assert "missed_by" in _placeholders(steps["texts"]["description"])
    assert not _placeholders(steps["init"]["description"])


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_every_error_code_of_the_validation_is_translated(name: str) -> None:
    """Each ``ERROR_*`` of ``validation.py`` (and the notify service one) has a message, and no message is unused."""
    codes = {value for key, value in vars(validation).items() if key.startswith("ERROR_") and isinstance(value, str)}
    translated = set(_load(name)["options"]["error"])

    assert {"invalid_duration", "invalid_expiry", "nothing_to_notify"} <= translated
    assert translated == codes | FLOW_ERRORS


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_expiry_errors_have_the_placeholders_the_flow_fills(name: str) -> None:
    """``invalid_expiry`` shows the bounds; ``invalid_duration`` and ``nothing_to_notify`` have no placeholder."""
    errors = _load(name)["options"]["error"]

    assert _placeholders(errors["invalid_expiry"]) == {"min", "max"}
    assert _placeholders(errors["invalid_duration"]) == set()
    assert _placeholders(errors["nothing_to_notify"]) == set()


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
@pytest.mark.parametrize("selector", ["timed_mode", "all_day_mode"])
def test_the_mode_selectors_translate_both_modes(name: str, selector: str) -> None:
    """The notify/ignore lists of the two kinds have a label for each value of ``KindMode``."""
    options = _load(name)["selector"][selector]["options"]

    assert set(options) == {mode.value for mode in KindMode}
    assert all(label.strip() for label in options.values())


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_the_config_flow_keeps_its_one_form(name: str) -> None:
    """The options flow grew, the config flow did not: one step, with its own errors."""
    config = _load(name)["config"]

    assert set(config["step"]) == {"user"}
    assert set(config["error"]) == {"no_recipients", "invalid_service", "unknown_service", "fallback_overlap"}


# --- the reminder lists (object selectors) ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
def test_the_reminder_selectors_name_and_describe_each_field_of_an_item(name: str, selector: str) -> None:
    """Each field of an item (duration and text) has a name and a description, and nothing else is translated."""
    translated = _load(name)["selector"][selector]

    assert set(translated) == {"fields"}
    assert set(translated["fields"]) == set(REMINDER_SELECTORS[selector])
    for field, texts in translated["fields"].items():
        assert set(texts) == {"name", "description"}, f"{selector}.{field}"
        assert texts["name"].strip(), f"{selector}.{field}"
        assert texts["description"].strip(), f"{selector}.{field}"


@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
@pytest.mark.parametrize("name", ["strings", "fr"])
def test_the_reminder_selector_strings_are_the_keys_of_english(name: str, selector: str) -> None:
    """The selector texts exist under the same paths in every file (``strings.json`` holds the English ones)."""
    english = _flatten(_load("en")["selector"][selector])
    other = _flatten(_load(name)["selector"][selector])

    assert set(other) == set(english)
    assert set(english) == {
        f"fields.{field}.{leaf}" for field in REMINDER_SELECTORS[selector] for leaf in ("name", "description")
    }


@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
def test_the_reminder_selector_strings_of_strings_json_are_the_english_ones(selector: str) -> None:
    """``strings.json`` and ``en.json`` agree on the two reminder selectors."""
    assert _load("strings")["selector"][selector] == _load("en")["selector"][selector]


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
def test_the_reminder_selector_strings_have_no_placeholder(name: str, selector: str) -> None:
    """A selector string is not filled by the integration: it holds no ``{placeholder}``."""
    flat = _flatten(_load(name)["selector"][selector])

    assert {path: _placeholders(text) for path, text in flat.items() if _placeholders(text)} == {}


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
def test_the_selectors_of_the_options_flow_are_all_translated(name: str) -> None:
    """The translated selectors are the two modes, the catch-up list and the two reminder lists, nothing else."""
    selectors = _load(name)["selector"]

    assert set(selectors) == {"timed_mode", "all_day_mode", "catch_up", *REMINDER_SELECTORS}


@pytest.mark.parametrize("name", ["strings", "en", "fr"])
@pytest.mark.parametrize(("step", "selector"), [("reminders", "reminders"), ("all_day", "all_day_reminders")])
def test_the_reminder_fields_of_the_forms_are_labelled_as_lists(name: str, step: str, selector: str) -> None:
    """The label of a reminder field in its form and the key of its selector are the same name."""
    steps = _load(name)["options"]["step"]

    assert selector in steps[step]["data"]
    assert selector in steps[step]["data_description"]
    assert selector in _load(name)["selector"]


def test_the_item_keys_are_the_stored_keys() -> None:
    """The keys of an item are the keys of the stored rules."""
    assert (ITEM_OFFSET, ITEM_DAYS, ITEM_TEXT) == ("offset", "days", "text")
