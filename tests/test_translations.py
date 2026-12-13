"""Checks of the translation files: the same keys everywhere, the same placeholders, and the rules of the formats."""

import re
from typing import Any

from custom_components.calendar_nevermiss import validation
from custom_components.calendar_nevermiss.config_flow import _MENU_OPTIONS
from custom_components.calendar_nevermiss.const import (
    DURATION_PLACEHOLDER,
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
    TEST_LABEL_KEYS,
    KindMode,
)
from custom_components.calendar_nevermiss.sensor import SENSORS
import pytest
import yaml

from .helpers import COMPONENT, load_translation

# The translated files checked one by one (``strings.json`` is asserted identical to ``en.json`` once, below).
TRANSLATIONS = ["en", "fr"]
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
# The menu that opens the options flow (its options are step ids), and the forms behind it with the fields each one
# shows (the form field names are the stored keys). ``save`` is a menu option only: it has no form.
MENU_OPTIONS = ["general", "reminders", "all_day", "hide", "replace", "texts", "test", "save"]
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
# The two reminder lists (object selectors): the key of the field, which is also its translation key, and the fields of
# one item (the duration, then the text).
REMINDER_SELECTORS = {"reminders": (ITEM_OFFSET, ITEM_TEXT), "all_day_reminders": (ITEM_DAYS, ITEM_TEXT)}
# Wordings that explained a duration of 0 as "at the start" / "the day itself" (the reminder boxes name it instead):
# none may come back in the texts about the reminders.
FORBIDDEN_ZERO_WORDINGS = ("0 (", "at 0", "à 0", "0 jour", "0 day", "offset 0", "décalage 0", " or 0", " ou 0")
PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
# Sections whose strings are shown by Home Assistant: their placeholders are filled by the integration.
SHOWN_SECTIONS = ("config", "options", "exceptions", "issues")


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


@pytest.mark.parametrize("name", ["fr"])
def test_every_file_has_the_keys_of_english(name: str) -> None:
    """The French file holds exactly the keys of the English one."""
    english = set(_flatten(load_translation("en")))

    other = set(_flatten(load_translation(name)))

    assert other - english == set()
    assert english - other == set()


def test_strings_json_is_the_english_file() -> None:
    """``strings.json`` is the source of the English translation, so the two are identical."""
    assert load_translation("strings") == load_translation("en")


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_issue_of_the_newer_store_has_its_placeholders_and_no_description(name: str) -> None:
    """The issue has no top-level description (its fix flow shows one) and its placeholders are fixed."""
    issue = load_translation(name)["issues"][ISSUE_UNSUPPORTED_STORAGE]

    assert "description" not in issue
    assert _placeholders(issue["title"]) == {"title"}
    assert _placeholders(issue["fix_flow"]["step"]["confirm"]["description"]) == {"title", "storage_key"}
    assert set(issue["fix_flow"]["abort"]) == {"entry_not_found", "not_in_error"}


@pytest.mark.parametrize("section", SHOWN_SECTIONS)
def test_french_strings_use_the_placeholders_of_the_english_ones(section: str) -> None:
    """A translated message keeps the placeholders of the original, or Home Assistant cannot fill it."""
    english = _flatten(load_translation("en")[section])
    french = _flatten(load_translation("fr")[section])

    for path, text in english.items():
        assert _placeholders(french[path]) == _placeholders(text), f"{section}.{path}"


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_no_value_has_a_quote_before_a_brace(name: str) -> None:
    """``'{`` starts a quoted section in the message format of Home Assistant, which would swallow the placeholder."""
    offenders = {path: text for path, text in _flatten(load_translation(name)).items() if "'{" in text or "}'" in text}

    assert offenders == {}


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_brace_belongs_to_a_well_formed_placeholder(name: str) -> None:
    """No value has a stray or doubled brace: each one opens or closes a ``{name}`` of letters and underscores."""
    for path, text in _flatten(load_translation(name)).items():
        stripped = re.sub(r"\{[a-z_]+\}", "", text)
        assert "{" not in stripped
        assert "}" not in stripped, path


# --- entities, actions and exceptions ---------------------------------------------------------------------------------


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_entity_has_a_name(name: str) -> None:
    """Each entity is named from its translation key, in every file, with a non-empty name and nothing else."""
    entities = load_translation(name)["entity"]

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


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_action_and_field_of_services_yaml_is_translated(name: str) -> None:
    """Each action has a name and a description, each of its fields too; no translated field is left over."""
    declared = yaml.safe_load(SERVICES_YAML.read_text(encoding="utf-8"))
    translated = load_translation(name)["services"]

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


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_exceptions_exist_with_their_placeholders(name: str) -> None:
    """Every exception of the integration has a message that uses exactly the placeholders the code fills in."""
    exceptions = load_translation(name)["exceptions"]

    assert set(exceptions) == set(EXCEPTIONS)
    for key, placeholders in EXCEPTIONS.items():
        assert set(exceptions[key]) == {"message"}, key
        assert _placeholders(exceptions[key]["message"]) == placeholders, f"{name}: {key}"


def test_every_translation_key_raised_by_the_code_exists() -> None:
    """A ``translation_key`` written in a module is a key of the exceptions, issues or sensors of the translations."""
    english = load_translation("en")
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


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_options_steps_are_the_menu_and_the_seven_forms_with_their_fields(name: str) -> None:
    """The options flow has the menu init, the seven forms (general ... test), and the result menu."""
    steps = load_translation(name)["options"]["step"]

    assert set(steps) == {"init", "test_result", *OPTIONS_STEPS}
    assert "save" not in steps
    for step, fields in OPTIONS_STEPS.items():
        assert steps[step]["title"].strip(), step
        assert steps[step]["description"].strip(), step
        assert set(steps[step]["data"]) == fields, step
        assert set(steps[step]["data_description"]) == fields, step
        for field in fields:
            assert steps[step]["data"][field].strip(), f"{step}.{field}"
            assert steps[step]["data_description"][field].strip(), f"{step}.{field}"


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_options_menu_labels_are_the_menu_options(name: str) -> None:
    """The menu has a title, a description and one label per option, in the order of the flow; it has no field."""
    menu = load_translation(name)["options"]["step"]["init"]

    assert set(menu) == {"title", "description", "menu_options"}
    assert menu["title"].strip()
    assert menu["description"].strip()
    assert list(menu["menu_options"]) == MENU_OPTIONS
    assert all(label.strip() for label in menu["menu_options"].values())
    assert list(menu["menu_options"]) == list(_MENU_OPTIONS)


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_options_test_result_is_a_menu_with_the_reminder_and_the_results(name: str) -> None:
    """The result menu has a title, a description with exactly two placeholders and the two navigation options."""
    result = load_translation(name)["options"]["step"]["test_result"]

    assert set(result) == {"title", "description", "menu_options"}
    assert result["title"].strip()
    assert _placeholders(result["description"]) == {"reminder", "results"}
    assert list(result["menu_options"]) == ["test", "init"]
    assert all(label.strip() for label in result["menu_options"].values())


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_options_test_form_is_described(name: str) -> None:
    """The test page has no placeholder and its field is labelled and described."""
    step = load_translation(name)["options"]["step"]["test"]

    assert _placeholders(step["description"]) == frozenset()
    assert step["data"]["reminder"].strip()
    assert step["data_description"]["reminder"].strip()


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_test_labels_are_in_common_and_only_three_take_a_duration(name: str) -> None:
    """Every word of the test page is under ``common``; only the before / after labels hold ``{duration}``."""
    common = load_translation(name)["common"]
    with_duration = {"test_label_timed_before", "test_label_timed_after", "test_label_all_day_before"}

    for key in TEST_LABEL_KEYS:
        assert common[key].strip(), key
        expected = {"duration"} if key in with_duration else set()
        assert _placeholders(common[key]) == expected, key
    assert all(DURATION_PLACEHOLDER in common[key] for key in with_duration)


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_options_menu_labels_name_the_pages(name: str) -> None:
    """The label of a page is the title of that page (the menu and the form agree)."""
    steps = load_translation(name)["options"]["step"]

    for page in OPTIONS_STEPS:
        if page != "general":
            assert steps["init"]["menu_options"][page] == steps[page]["title"]


def test_options_step_titles_in_english() -> None:
    """The two reminder pages are titled for their kind of events."""
    steps = load_translation("en")["options"]["step"]

    assert steps["reminders"]["title"] == "Reminders - Timed events"
    assert steps["all_day"]["title"] == "Reminders - All-day events"


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_option_steps_that_take_markers_say_so(name: str) -> None:
    """The three forms that take texts show the list of markers; the others do not use the placeholder."""
    steps = load_translation(name)["options"]["step"]

    for step in ("reminders", "all_day", "texts"):
        assert "markers" in _placeholders(steps[step]["description"]), step
    assert "missed_by" in _placeholders(steps["texts"]["description"])
    assert not _placeholders(steps["init"]["description"])
    assert not _placeholders(steps["general"]["description"])


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_every_error_code_of_the_validation_is_translated(name: str) -> None:
    """Each ``ERROR_*`` of ``validation.py`` (and the notify service one) has a message, and no message is unused."""
    codes = {value for key, value in vars(validation).items() if key.startswith("ERROR_") and isinstance(value, str)}
    translated = set(load_translation(name)["options"]["error"])

    assert {"invalid_duration", "invalid_expiry", "nothing_to_notify", "missed_requires_zero_reminders"} <= translated
    assert translated == codes


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_expiry_errors_have_the_placeholders_the_flow_fills(name: str) -> None:
    """``invalid_expiry`` shows the bounds; ``invalid_duration`` and ``nothing_to_notify`` have no placeholder."""
    errors = load_translation(name)["options"]["error"]

    assert _placeholders(errors["invalid_expiry"]) == {"min", "max"}
    assert _placeholders(errors["invalid_duration"]) == set()
    assert _placeholders(errors["nothing_to_notify"]) == set()
    assert _placeholders(errors["missed_requires_zero_reminders"]) == set()


@pytest.mark.parametrize("name", TRANSLATIONS)
@pytest.mark.parametrize("selector", ["timed_mode", "all_day_mode"])
def test_the_mode_selectors_translate_both_modes(name: str, selector: str) -> None:
    """The notify/ignore lists of the two kinds have a label for each value of ``KindMode``."""
    options = load_translation(name)["selector"][selector]["options"]

    assert set(options) == {mode.value for mode in KindMode}
    assert all(label.strip() for label in options.values())


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_the_config_flow_keeps_its_one_form(name: str) -> None:
    """The options flow grew, the config flow did not: one step, with its own errors."""
    config = load_translation(name)["config"]

    assert set(config["step"]) == {"user"}
    assert set(config["error"]) == {"no_recipients", "fallback_overlap"}
    assert set(config["abort"]) == {"already_configured", "no_notify_entities"}


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_the_no_notify_entities_abort_is_translated_in_every_file(name: str) -> None:
    """The abort of a flow started without any notify entity has a message, without placeholder, in the three files."""
    abort = load_translation(name)["config"]["abort"]
    message = abort["no_notify_entities"]

    assert message.strip()
    assert not _placeholders(message)
    assert "no_notify_services" not in abort


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_the_removed_recipient_and_catch_up_keys_are_gone(name: str) -> None:
    """Nothing is left of the catch-up option, the free typing errors or the service checks, anywhere."""
    translation = load_translation(name)
    paths = set(_flatten(translation))

    assert "selector" in translation
    assert "catch_up" not in translation["selector"]
    for flow in ("config", "options"):
        assert not {"invalid_service", "unknown_service"} & set(translation[flow]["error"])
    assert not {path for path in paths if "catch_up" in path or "invalid_service" in path or "unknown_service" in path}


# --- the reminder lists (object selectors) ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", TRANSLATIONS)
@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
def test_the_reminder_selectors_name_and_describe_each_field_of_an_item(name: str, selector: str) -> None:
    """Each field of an item (duration and text) has a name and a description, and nothing else is translated."""
    translated = load_translation(name)["selector"][selector]

    assert set(translated) == {"fields"}
    assert set(translated["fields"]) == set(REMINDER_SELECTORS[selector])
    for field, texts in translated["fields"].items():
        assert set(texts) == {"name", "description"}, f"{selector}.{field}"
        assert texts["name"].strip(), f"{selector}.{field}"
        assert texts["description"].strip(), f"{selector}.{field}"


@pytest.mark.parametrize("name", TRANSLATIONS)
@pytest.mark.parametrize("selector", REMINDER_SELECTORS)
def test_the_reminder_selector_strings_have_no_placeholder(name: str, selector: str) -> None:
    """A selector string is not filled by the integration: it holds no ``{placeholder}``."""
    flat = _flatten(load_translation(name)["selector"][selector])

    assert {path: _placeholders(text) for path, text in flat.items() if _placeholders(text)} == {}


@pytest.mark.parametrize("name", TRANSLATIONS)
def test_the_selectors_of_the_options_flow_are_all_translated(name: str) -> None:
    """The translated selectors are the two modes, the two reminder lists and the replacement list, nothing else."""
    selectors = load_translation(name)["selector"]

    assert set(selectors) == {"timed_mode", "all_day_mode", "replacements", *REMINDER_SELECTORS}


# --- the start reminder boxes (revision 14) ---------------------------------------------------------------------------


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_the_start_reminder_boxes_and_their_errors_are_translated(name: str) -> None:
    """The four form-only fields have a label and a description, and the two in-list errors a message without placeholder."""
    translation = load_translation(name)["options"]
    timed = translation["step"]["reminders"]
    all_day = translation["step"]["all_day"]

    for step, fields in ((timed, ("start_reminder", "start_text")), (all_day, ("same_day_reminder", "same_day_text"))):
        for field in fields:
            assert step["data"][field].strip(), field
            assert step["data_description"][field].strip(), field
    for code in ("start_in_list", "same_day_in_list"):
        assert translation["error"][code].strip(), code
        assert not _placeholders(translation["error"][code]), code


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_no_text_about_reminders_explains_zero_as_the_start(name: str) -> None:
    """The box names the start reminder: no text of the reminder pages, lists and errors explains a 0 any more."""
    translation = load_translation(name)
    shown = {
        "options.step.reminders": translation["options"]["step"]["reminders"],
        "options.step.all_day": translation["options"]["step"]["all_day"],
        "options.step.general.data_description.missed_enabled": translation["options"]["step"]["general"][
            "data_description"
        ]["missed_enabled"],
        "selector.reminders": translation["selector"]["reminders"],
        "selector.all_day_reminders": translation["selector"]["all_day_reminders"],
        "options.error": translation["options"]["error"],
    }

    for prefix, node in shown.items():
        for path, text in _flatten(node, prefix).items():
            for forbidden in FORBIDDEN_ZERO_WORDINGS:
                assert forbidden not in text.lower(), f"{name}: {path} contains {forbidden!r}"


@pytest.mark.parametrize("key", ["start_reminder", "start_text", "same_day_reminder", "same_day_text"])
def test_the_start_reminder_fields_have_the_same_placeholders_in_every_file(key: str) -> None:
    """The labels and descriptions of the new fields use the same placeholders in the three files."""
    for step in ("reminders", "all_day"):
        english = load_translation("en")["options"]["step"][step]
        for name in ("fr", "strings"):
            other = load_translation(name)["options"]["step"][step]
            for section in ("data", "data_description"):
                if key in english[section]:
                    assert _placeholders(other[section][key]) == _placeholders(english[section][key]), (step, key)


# --- hide events and replace words (revision 17) ----------------------------------------------------------------------


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_the_replacement_selector_names_and_describes_its_two_fields(name: str) -> None:
    """The replacement list translates the text to replace and its replacement, with a name and a description each."""
    translated = load_translation(name)["selector"]["replacements"]

    assert set(translated) == {"fields"}
    assert set(translated["fields"]) == {ITEM_SEARCH, ITEM_REPLACE}
    for field, texts in translated["fields"].items():
        assert set(texts) == {"name", "description"}, field
        assert texts["name"].strip(), field
        assert texts["description"].strip(), field
        assert not _placeholders(texts["name"] + texts["description"]), field


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
@pytest.mark.parametrize("step", ["hide", "replace"])
def test_the_hide_and_replace_pages_have_no_placeholder(name: str, step: str) -> None:
    """Nothing is filled into the texts of the two pages (no brace at all): they show the same text everywhere."""
    page = load_translation(name)["options"]["step"][step]

    for path, text in _flatten(page, step).items():
        assert not {"{", "}"} & set(text), path


@pytest.mark.parametrize("name", [*TRANSLATIONS, "strings"])
def test_the_hide_and_replace_errors_are_translated(name: str) -> None:
    """The three new errors have a message; ``invalid_pattern`` holds exactly ``{error}``, the others no placeholder."""
    errors = load_translation(name)["options"]["error"]

    assert _placeholders(errors["invalid_pattern"]) == {"error"}
    assert errors["invalid_pattern"].count("{") == 1
    for code in ("pattern_matches_empty", "empty_search"):
        assert errors[code].strip(), code
        assert not _placeholders(errors[code]), code
    assert _placeholders(errors["text_too_long"]) == {"max"}
