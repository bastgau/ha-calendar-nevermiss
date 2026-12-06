"""Checks of the translation files: the same keys everywhere, the same placeholders, and the rules of the formats."""

import json
from pathlib import Path
import re
from typing import Any

from custom_components.calendar_nevermiss.const import DOMAIN, ISSUE_UNSUPPORTED_STORAGE
import pytest

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
FILES = {
    "strings": COMPONENT / "strings.json",
    "en": COMPONENT / "translations" / "en.json",
    "fr": COMPONENT / "translations" / "fr.json",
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
