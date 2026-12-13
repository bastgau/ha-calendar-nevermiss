"""Checks of the translation files: the same keys and placeholders everywhere, and what each flow, action and entity needs."""

import re
from typing import Any

from custom_components.calendar_nevermiss import validation
from custom_components.calendar_nevermiss.config_flow import _MENU_OPTIONS
from custom_components.calendar_nevermiss.const import (
    ISSUE_UNSUPPORTED_STORAGE,
    ITEM_DAYS,
    ITEM_OFFSET,
    ITEM_REPLACE,
    ITEM_SEARCH,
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

from .helpers import COMPONENT, load_translation

# ``strings.json`` is asserted identical to ``en.json`` once, so only the two translations are looped.
TRANSLATIONS = ["en", "fr"]
SERVICES_YAML = COMPONENT / "services.yaml"
ACTIONS = {SERVICE_RUN_NOW, SERVICE_RESEND, SERVICE_CLEAR_QUEUE, SERVICE_TEST_NOTIFICATION}
# The exceptions raised by the integration, and the placeholders each message is filled with.
EXCEPTIONS = {
    "entry_not_found": {"entry_id"},
    "entry_not_loaded": {"title"},
    "nothing_to_resend": set(),
    "storage_unreadable": {"storage_key"},
    "unsupported_storage_version": {"storage_key"},
}
ENTITY_NAMES = {"sensor": {"pending", "last_error", "last_success"}, "binary_sensor": {"send_problem"}}
# The forms behind the menu of the options flow, with the fields each one shows (``save`` is a menu option only).
OPTIONS_STEPS = {
    "general": {
        "recipients",
        "fallback_recipients",
        "expiry_minutes",
        "missed_enabled",
        "missed_expiry_minutes",
        "group",
    },
    "reminders": {"timed_mode", "timed_ignored_log", "start_reminder", "start_text", "reminders"},
    "all_day": {
        "all_day_mode",
        "all_day_ignored_log",
        "all_day_time",
        "same_day_reminder",
        "same_day_text",
        "all_day_reminders",
    },
    "hide": {"hidden_words", "hidden_pattern"},
    "replace": {"replacements"},
    "texts": {"title_text", "ongoing_text", "past_text", "missed_text"},
    "test": {"reminder"},
}
# The object selectors (lists), by translation key, and the fields of one item.
ITEM_SELECTORS = {
    "reminders": {ITEM_OFFSET, ITEM_TEXT},
    "all_day_reminders": {ITEM_DAYS, ITEM_TEXT},
    "replacements": {ITEM_SEARCH, ITEM_REPLACE},
}
# The errors whose message is filled with something by the flows (the others are checked for being the same everywhere).
ERROR_PLACEHOLDERS = {"invalid_expiry": {"min", "max"}, "text_too_long": {"max"}, "invalid_pattern": {"error"}}
# Wordings that explained a duration of 0 as "at the start" / "the day itself" (the boxes name it instead).
FORBIDDEN_ZERO_WORDINGS = ("0 (", "at 0", "à 0", "0 jour", "0 day", "offset 0", "décalage 0", " or 0", " ou 0")
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")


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


def test_strings_json_is_the_english_file() -> None:
    """``strings.json`` is the source of the English translation, so the two are identical."""
    assert load_translation("strings") == load_translation("en")


def test_french_has_the_keys_and_placeholders_of_english() -> None:
    """The French file holds exactly the keys of the English one, each with the same placeholders."""
    english = _flatten(load_translation("en"))
    french = _flatten(load_translation("fr"))

    assert french.keys() == english.keys()
    assert {path for path, text in english.items() if _placeholders(french[path]) != _placeholders(text)} == set()


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_brace_belongs_to_a_well_formed_placeholder(name: str) -> None:
    """No value has a stray brace or a quote next to one (``'{`` would swallow the placeholder in the message format)."""
    for path, text in _flatten(load_translation(name)).items():
        assert "'{" not in text
        assert "}'" not in text
        stripped = re.sub(r"\{[a-z_]+\}", "", text)
        assert "{" not in stripped
        assert "}" not in stripped, path


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_entities_exceptions_and_issue_are_translated(name: str) -> None:
    """Entities are named, exceptions and the storage issue have their messages with the placeholders the code fills in."""
    translation = load_translation(name)
    entities = translation["entity"]
    exceptions = translation["exceptions"]
    issue = translation["issues"][ISSUE_UNSUPPORTED_STORAGE]

    assert {platform: set(keys) for platform, keys in entities.items()} == ENTITY_NAMES
    assert all(entity["name"].strip() for keys in entities.values() for entity in keys.values())
    assert {description.translation_key for description in SENSORS} == ENTITY_NAMES["sensor"]
    assert {key: _placeholders(value["message"]) for key, value in exceptions.items()} == EXCEPTIONS
    assert "description" not in issue
    assert _placeholders(issue["title"]) == {"title"}
    assert _placeholders(issue["fix_flow"]["step"]["confirm"]["description"]) == {"title", "storage_key"}
    assert set(issue["fix_flow"]["abort"]) == {"entry_not_found", "not_in_error"}


def test_every_translation_key_raised_by_the_code_exists() -> None:
    """A ``translation_key`` written in a module is a key of the exceptions, issues or sensors of the translations."""
    english = load_translation("en")
    keys: set[str] = set()
    for module in COMPONENT.glob("*.py"):
        keys.update(re.findall(r'translation_key="([a-z_]+)"', module.read_text(encoding="utf-8")))

    assert keys - (set(english["exceptions"]) | set(english["issues"]) | ENTITY_NAMES["sensor"]) == set()
    assert set(EXCEPTIONS) <= keys


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_action_and_field_of_services_yaml_is_translated(name: str) -> None:
    """``services.yaml`` holds the four actions; each has a name and a description, each field too, nothing left over."""
    declared = yaml.safe_load(SERVICES_YAML.read_text(encoding="utf-8"))
    translated = load_translation(name)["services"]

    assert set(declared) == set(translated) == ACTIONS
    for action, definition in declared.items():
        assert translated[action]["name"].strip(), action
        assert translated[action]["description"].strip(), action
        fields = translated[action]["fields"]
        assert set(fields) == set(definition["fields"]), action
        for field, texts in fields.items():
            assert set(texts) == {"name", "description"}, f"{action}.{field}"
            assert all(text.strip() for text in texts.values()), f"{action}.{field}"


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_config_flow_has_one_form_with_its_errors_and_aborts(name: str) -> None:
    """The config flow has one step, its two errors and two aborts (no message left for the removed service checks)."""
    config = load_translation(name)["config"]

    assert set(config["step"]) == {"user"}
    assert set(config["error"]) == {"no_recipients", "fallback_overlap"}
    assert set(config["abort"]) == {"already_configured", "no_notify_entities"}
    assert not _placeholders(config["abort"]["no_notify_entities"])


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_options_steps_are_the_menu_the_forms_and_the_result_menu(name: str) -> None:
    """The menu lists the pages in the order of the flow, each form has its fields, the result menu its two options."""
    steps = load_translation(name)["options"]["step"]
    menu = steps["init"]

    assert set(steps) == {"init", "test_result", *OPTIONS_STEPS}
    assert set(menu) == {"title", "description", "menu_options"}
    assert list(menu["menu_options"]) == list(_MENU_OPTIONS)
    assert all(label.strip() for label in menu["menu_options"].values())
    for step, fields in OPTIONS_STEPS.items():
        assert steps[step]["title"].strip(), step
        assert steps[step]["description"].strip(), step
        assert set(steps[step]["data"]) == fields, step
        assert set(steps[step]["data_description"]) == fields, step
        assert all(text.strip() for text in (*steps[step]["data"].values(), *steps[step]["data_description"].values()))
        if step != "general":
            assert menu["menu_options"][step] == steps[step]["title"]
    result = steps["test_result"]
    assert set(result) == {"title", "description", "menu_options"}
    assert _placeholders(result["description"]) == {"reminder", "results"}
    assert list(result["menu_options"]) == ["test", "init"]


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_the_forms_that_take_texts_show_the_markers(name: str) -> None:
    """The three forms that take texts show the list of markers, the missed one also ``{missed_by}``; no other uses it."""
    steps = load_translation(name)["options"]["step"]

    for step in ("reminders", "all_day", "texts"):
        assert "markers" in _placeholders(steps[step]["description"]), step
    assert "missed_by" in _placeholders(steps["texts"]["description"])
    for step in ("init", "general", "test", "hide", "replace"):
        assert not _placeholders(steps[step]["description"]), step


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_error_code_of_the_validation_is_translated(name: str) -> None:
    """Each ``ERROR_*`` of ``validation.py`` has a message, no message is unused, and the bounds are filled in."""
    codes = {value for key, value in vars(validation).items() if key.startswith("ERROR_") and isinstance(value, str)}
    errors = load_translation(name)["options"]["error"]

    assert set(errors) == codes
    for code, placeholders in ERROR_PLACEHOLDERS.items():
        assert _placeholders(errors[code]) == placeholders, code


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_selector_is_translated(name: str) -> None:
    """The selectors are the two modes (one label per ``KindMode``) and the three item lists (name, description per field)."""
    selectors = load_translation(name)["selector"]

    assert set(selectors) == {"timed_mode", "all_day_mode", *ITEM_SELECTORS}
    for mode in ("timed_mode", "all_day_mode"):
        assert set(selectors[mode]["options"]) == {kind.value for kind in KindMode}
    for selector, items in ITEM_SELECTORS.items():
        translated = selectors[selector]
        assert set(translated) == {"fields"}
        assert set(translated["fields"]) == items
        for field, texts in translated["fields"].items():
            assert set(texts) == {"name", "description"}, f"{selector}.{field}"
            assert all(text.strip() and not _placeholders(text) for text in texts.values()), f"{selector}.{field}"


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_nothing_is_left_of_the_removed_options_and_wordings(name: str) -> None:
    """No catch-up option, no free-typing error, and no text that explains a 0 as "the start" (the boxes name it)."""
    translation = load_translation(name)
    paths = _flatten(translation)

    assert not {
        path for path in paths if any(word in path for word in ("catch_up", "invalid_service", "unknown_service"))
    }
    shown = {
        path: text
        for path, text in paths.items()
        if path.startswith(
            (
                "options.step.reminders",
                "options.step.all_day",
                "selector.reminders",
                "selector.all_day",
                "options.error",
                "options.step.general.data_description.missed_enabled",
            )
        )
    }
    for path, text in shown.items():
        for forbidden in FORBIDDEN_ZERO_WORDINGS:
            assert forbidden not in text.lower(), f"{path} contains {forbidden!r}"
