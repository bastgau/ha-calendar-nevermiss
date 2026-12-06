"""Checks of the translation files: the same keys everywhere, the same placeholders, and the rules of the formats."""

import json
from pathlib import Path
import re
from typing import Any

from custom_components.calendar_nevermiss.const import (
    DOMAIN,
    ISSUE_UNSUPPORTED_STORAGE,
    SERVICE_CLEAR_QUEUE,
    SERVICE_RESEND,
    SERVICE_RUN_NOW,
    SERVICE_TEST_NOTIFICATION,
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
