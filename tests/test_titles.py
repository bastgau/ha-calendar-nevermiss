"""Tests of the pure title rules: hidden words, hidden pattern and word replacements."""

import logging
import re

from custom_components.calendar_nevermiss.const import EVENT_FIELD_MAX_LEN
from custom_components.calendar_nevermiss.titles import (
    Replacement,
    TitleRules,
    compile_pattern,
    hidden_words,
    normalize_title,
    replacement_list,
)
import pytest

MESSAGE = "too much"


def _rules(*words: str, pattern: str = "") -> TitleRules:
    """Return the rules hiding the given words and pattern."""
    return TitleRules.from_options(list(words), pattern, [])


def _replacing(*pairs: tuple[str, str]) -> TitleRules:
    """Return the rules making the given replacements, in order."""
    return TitleRules.from_options([], "", [{"search": search, "replace": replace} for search, replace in pairs])


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("POUBELLES", "poubelles"),
        ("Évènement", "evenement"),
        ("Straße", "strasse"),
        ("Cœur", "cœur"),
        ("  Sortir les  Poubelles ", "sortir les poubelles"),
        ("a\t\tb\nc", "a b c"),
        ("́", ""),
    ],
)
def test_normalize_title(text: str, expected: str) -> None:
    """Case, accents and repeated spaces are dropped; ligatures without a decomposition are kept."""
    assert normalize_title(text) == expected


def test_stored_words_and_replacements_are_cleaned() -> None:
    """Only lists and tuples are read; bad items go, words are stripped and unique once normalised, spaces of a search stay."""
    raw_words = ["  Poubelle ", "", 3, None, "poubelle", "POUBELLE", "Anniversaire", "évènement", "Evenement"]
    raw_replacements = [
        "not a mapping",
        {"search": "  ", "replace": "x"},
        {"search": 4, "replace": "x"},
        {"search": " - anniversaire", "replace": ""},
        {"search": "a"},
        {"search": "b", "replace": 5},
        {"search": "c", "replace": "d"},
    ]

    assert hidden_words(raw_words) == ["Poubelle", "Anniversaire", "évènement"]
    assert hidden_words(("a", "b")) == ["a", "b"]
    assert replacement_list(raw_replacements) == [
        Replacement(" - anniversaire", ""),
        Replacement("a", ""),
        Replacement("b", ""),
        Replacement("c", "d"),
    ]
    for raw in (None, "poubelle", {"a": "b"}, 5):
        assert not hidden_words(raw)
        assert not replacement_list(raw)


def test_compile_pattern_is_case_insensitive_and_reports_every_failure_as_re_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid expression ignores the case; one that does not compile, overflows or recurses too deep raises ``re.error``."""
    assert compile_pattern("^sortir").search("SORTIR les poubelles")
    with pytest.raises(re.error):
        compile_pattern("(")

    def overflow(*_args: object) -> re.Pattern[str]:
        raise OverflowError(MESSAGE)

    monkeypatch.setattr(re, "compile", overflow)
    with pytest.raises(re.error) as caught:
        compile_pattern("a")
    assert MESSAGE in str(caught.value)


def test_from_options_builds_the_rules() -> None:
    """Nothing gives the empty rules; words are normalised, the pattern compiled once, replacements keep their order."""
    assert (
        TitleRules.from_options(None, None, None) == TitleRules() == TitleRules(words=(), pattern=None, replacements=())
    )
    assert isinstance(hash(TitleRules()), int)
    for pattern in ("", "   ", 5):
        assert TitleRules.from_options([], pattern, []).pattern is None

    rules = TitleRules.from_options(
        ["  Évènement ", "poubelle", "POUBELLE"], "^sortir", [{"search": "b", "replace": ""}, {"search": "a"}]
    )

    assert rules.words == ("evenement", "poubelle")
    assert rules.pattern is not None
    assert rules.pattern.flags & re.IGNORECASE
    assert rules.replacements == (Replacement("b", ""), Replacement("a", ""))


def test_from_options_an_invalid_stored_pattern_is_dropped_with_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    """A pattern that does not compile (hand-edited entry) is ignored, the words still work."""
    with caplog.at_level(logging.WARNING):
        rules = TitleRules.from_options(["poubelle"], "(", [])

    assert (rules.pattern, rules.words) == (None, ("poubelle",))
    assert [r.levelno for r in caplog.records] == [logging.WARNING]
    assert "hidden pattern" in caplog.records[0].getMessage()


@pytest.mark.parametrize(
    ("rules", "title", "hidden"),
    [
        (_rules("poubelle"), "Sortir les poubelles", True),
        (_rules("poubelle"), "SORTIR  LES   POUBELLES ", True),
        (_rules("evenement"), "Événement", True),
        (_rules("Événement"), "evenement du jour", True),
        (_rules("les  poubelles"), "Sortir les poubelles", True),
        (_rules("art"), "Départ", True),
        (_rules("poubelle"), "Dentist", False),
        (_rules(pattern="^sortir"), "SORTIR les poubelles", True),
        (_rules(pattern="^sortir"), "Ne pas sortir", False),
        (_rules(pattern="evenement"), "Événement", False),
        (_rules("poubelle", pattern="^golf"), "Golf du dimanche", True),
        (_rules("poubelle", pattern="^golf"), "Dentist", False),
        (TitleRules(), "Sortir les poubelles", False),
    ],
    ids=[
        "owner_example",
        "case_and_spaces",
        "accents_in_title",
        "accents_in_word",
        "inner_spaces",
        "inside_a_longer_word",
        "no_match",
        "pattern",
        "pattern_anchored",
        "pattern_keeps_accents",
        "union_pattern",
        "union_no_match",
        "no_rules",
    ],
)
def test_is_hidden(rules: TitleRules, title: str, hidden: bool) -> None:
    """Words match the normalised title anywhere; the pattern is searched in the original title; either suffices."""
    assert rules.is_hidden(title) is hidden


@pytest.mark.parametrize(
    ("rules", "title", "expected"),
    [
        (_replacing((" - anniversaire", "")), "Bastien - Anniversaire", "Bastien"),
        (_replacing(("anniversaire", "")), "Fête anniversaíre", "Fête anniversaíre"),
        (_replacing(("a", "b"), ("b", "c")), "a", "c"),
        (_replacing(("b", "c"), ("a", "b")), "a", "b"),
        (_replacing((".", "X")), "a.b", "aXb"),
        (_replacing(("(", "X")), "f(x)", "fXx)"),
        (_replacing(("x", "\\1")), "<x>", "<\\1>"),
        (_replacing(("a", "o")), "banana A", "bonono o"),
        (_replacing(("x", "")), "  a x  b  ", "a b"),
        (_replacing(("zzz", "")), "a   b", "a b"),
        (_replacing(("Anniversaire", "")), "Anniversaire", "Anniversaire"),
        (TitleRules(), "  a  b ", "  a  b "),
    ],
    ids=[
        "owner_example",
        "literal_accents",
        "in_order",
        "order_matters",
        "dot_is_literal",
        "bracket_is_literal",
        "backslash_is_literal",
        "every_occurrence",
        "collapsed_and_stripped",
        "no_match_still_collapses",
        "empty_result_keeps_the_title",
        "no_replacement_unchanged",
    ],
)
def test_display(rules: TitleRules, title: str, expected: str) -> None:
    """Replacements are literal, case-insensitive, applied in order; the result is collapsed, an empty one keeps the title."""
    assert rules.display(title) == expected


def test_display_growth_is_bounded() -> None:
    """A replacement that makes the title longer cannot go beyond the field cap."""
    assert len(_replacing(("a", "a" * 200)).display("a" * EVENT_FIELD_MAX_LEN)) <= EVENT_FIELD_MAX_LEN
