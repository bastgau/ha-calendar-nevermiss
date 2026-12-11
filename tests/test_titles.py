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


# --- normalize_title ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("POUBELLES", "poubelles"),
        ("Évènement", "evenement"),
        ("Straße", "strasse"),
        ("Cœur", "cœur"),
        ("  Sortir les  Poubelles ", "sortir les poubelles"),
        ("a\t\tb\nc", "a b c"),
        ("", ""),
        ("   ", ""),
        ("́", ""),
    ],
)
def test_normalize_title(text: str, expected: str) -> None:
    """Case, accents and repeated spaces are dropped; ligatures without a decomposition are kept."""
    assert normalize_title(text) == expected


# --- hidden_words ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, "poubelle", {"a": "b"}, 5])
def test_hidden_words_of_something_that_is_not_a_list_is_empty(raw: object) -> None:
    """Only a list or a tuple holds words."""
    assert not hidden_words(raw)


def test_hidden_words_cleans_the_list() -> None:
    """Blank and non-string items go, words are stripped, duplicates on the normalised form go, the order stays."""
    raw = ["  Poubelle ", "", "   ", 3, None, "poubelle", "POUBELLE", "Anniversaire", "́", "évènement", "Evenement"]

    assert hidden_words(raw) == ["Poubelle", "Anniversaire", "évènement"]


def test_hidden_words_accepts_a_tuple() -> None:
    """A tuple is read like a list."""
    assert hidden_words(("a", "b")) == ["a", "b"]


# --- replacement_list --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [None, "x", {"search": "a"}, 4])
def test_replacement_list_of_something_that_is_not_a_list_is_empty(raw: object) -> None:
    """Only a list or a tuple holds replacements."""
    assert not replacement_list(raw)


def test_replacement_list_reads_the_items() -> None:
    """Bad items are dropped, a missing or non-string replacement reads as empty, spaces of the search are kept."""
    raw = [
        "not a mapping",
        {"search": "  ", "replace": "x"},
        {"search": 4, "replace": "x"},
        {"replace": "x"},
        {"search": " - anniversaire", "replace": ""},
        {"search": "a"},
        {"search": "b", "replace": 5},
        {"search": "c", "replace": "d"},
    ]

    assert replacement_list(raw) == [
        Replacement(" - anniversaire", ""),
        Replacement("a", ""),
        Replacement("b", ""),
        Replacement("c", "d"),
    ]


def test_replacement_list_accepts_a_tuple() -> None:
    """A tuple is read like a list."""
    assert replacement_list(({"search": "a", "replace": "b"},)) == [Replacement("a", "b")]


# --- compile_pattern ---------------------------------------------------------------------------------------------------


def test_compile_pattern_is_case_insensitive() -> None:
    """A valid expression gives a compiled pattern that ignores the case."""
    pattern = compile_pattern("^sortir")

    assert isinstance(pattern, re.Pattern)
    assert pattern.flags & re.IGNORECASE
    assert pattern.search("SORTIR les poubelles")


def test_compile_pattern_refuses_a_bad_expression() -> None:
    """An expression that does not compile raises ``re.error``."""
    with pytest.raises(re.error):
        compile_pattern("(")


@pytest.mark.parametrize("raised", [OverflowError, RecursionError])
def test_compile_pattern_turns_the_other_compile_failures_into_re_error(
    monkeypatch: pytest.MonkeyPatch, raised: type[Exception]
) -> None:
    """An overflow or a too deep recursion while compiling is reported as ``re.error``."""

    def fail(*_args: object) -> re.Pattern[str]:
        raise raised(MESSAGE)

    monkeypatch.setattr(re, "compile", fail)

    with pytest.raises(re.error) as caught:
        compile_pattern("a")
    assert MESSAGE in str(caught.value)


# --- TitleRules.from_options -------------------------------------------------------------------------------------------


def test_from_options_of_nothing_is_the_empty_rules() -> None:
    """Without options there is no word, no pattern and no replacement."""
    assert TitleRules.from_options(None, None, None) == TitleRules()
    assert TitleRules.from_options([], "", []) == TitleRules()
    assert TitleRules() == TitleRules(words=(), pattern=None, replacements=())


@pytest.mark.parametrize("pattern", ["", "   ", None, 5, ["^a"]])
def test_from_options_a_blank_or_non_string_pattern_is_none(pattern: object) -> None:
    """Only a non-blank string is a pattern."""
    assert TitleRules.from_options([], pattern, []).pattern is None


def test_from_options_normalises_the_words_and_compiles_the_pattern_once() -> None:
    """The words are normalised and unique, the pattern is compiled case-insensitive, replacements keep their order."""
    rules = TitleRules.from_options(
        ["  Évènement ", "poubelle", "POUBELLE"], "^sortir", [{"search": "b", "replace": ""}, {"search": "a"}]
    )

    assert rules.words == ("evenement", "poubelle")
    assert isinstance(rules.pattern, re.Pattern)
    assert rules.pattern.flags & re.IGNORECASE
    assert rules.replacements == (Replacement("b", ""), Replacement("a", ""))


def test_from_options_an_invalid_stored_pattern_is_dropped_with_one_warning(caplog: pytest.LogCaptureFixture) -> None:
    """A pattern that does not compile (hand-edited entry) is ignored, the words still work."""
    with caplog.at_level(logging.WARNING):
        rules = TitleRules.from_options(["poubelle"], "(", [])

    assert rules.pattern is None
    assert rules.words == ("poubelle",)
    warnings = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "hidden pattern" in warnings[0].getMessage()


def test_rules_are_hashable_and_frozen() -> None:
    """The empty rules can be a dataclass default: they are hashable and cannot be changed."""
    assert isinstance(hash(TitleRules()), int)
    with pytest.raises(AttributeError):
        TitleRules().words = ("a",)  # type: ignore[misc]


# --- is_hidden ---------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    ["Sortir les poubelles", "SORTIR LES POUBELLES", "sortir les poubelles ", "Sortir  les   poubelles", "Poubelle"],
)
def test_the_owner_example_poubelle_hides_the_bin_events(title: str) -> None:
    """The word ``poubelle`` hides every spelling of "Sortir les poubelles"."""
    assert _rules("poubelle").is_hidden(title)


def test_a_word_ignores_accents() -> None:
    """``evenement`` hides "Événement" and the other way round."""
    assert _rules("evenement").is_hidden("Événement")
    assert _rules("Événement").is_hidden("evenement du jour")


def test_a_word_with_inner_spaces_matches_on_the_normalised_title() -> None:
    """``les  poubelles`` (two spaces) hides "Sortir les poubelles"."""
    assert _rules("les  poubelles").is_hidden("Sortir les poubelles")


def test_a_word_inside_a_longer_word_hides_the_event() -> None:
    """A word matches anywhere in the title (documented limit): ``art`` hides "Départ"."""
    assert _rules("art").is_hidden("Départ")


@pytest.mark.parametrize("title", ["Dentist", "", "Sortir"])
def test_a_title_without_the_word_is_not_hidden(title: str) -> None:
    """No match, no hiding."""
    assert not _rules("poubelle").is_hidden(title)


def test_the_pattern_is_searched_case_insensitive_in_the_title() -> None:
    """``^sortir`` hides "Sortir les poubelles" and not "Ne pas sortir"."""
    rules = _rules(pattern="^sortir")

    assert rules.is_hidden("Sortir les poubelles")
    assert rules.is_hidden("SORTIR")
    assert not rules.is_hidden("Ne pas sortir")


def test_the_pattern_sees_the_original_title_without_folding_accents() -> None:
    """A pattern ``evenement`` does not hide "Événement" (only the words ignore accents)."""
    assert not _rules(pattern="evenement").is_hidden("Événement")


def test_words_or_pattern_either_suffices() -> None:
    """The rules are a union."""
    rules = _rules("poubelle", pattern="^golf")

    assert rules.is_hidden("Les poubelles")
    assert rules.is_hidden("Golf du dimanche")
    assert not rules.is_hidden("Dentist")


def test_without_rules_nothing_is_hidden() -> None:
    """The empty rules hide nothing, not even an empty title."""
    assert not TitleRules().is_hidden("Sortir les poubelles")
    assert not TitleRules().is_hidden("")


# --- display -----------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("title", ["Bastien - anniversaire", "Bastien - Anniversaire", "Bastien - ANNIVERSAIRE"])
def test_the_owner_example_removes_the_suffix(title: str) -> None:
    """The text " - anniversaire" replaced by nothing turns "Bastien - anniversaire" into "Bastien", whatever the case."""
    assert _replacing((" - anniversaire", "")).display(title) == "Bastien"


def test_the_search_is_literal_for_the_accents() -> None:
    """Replacement is case-insensitive only: another accent does not match."""
    assert _replacing(("anniversaire", "")).display("Fête anniversaíre") == "Fête anniversaíre"


def test_the_replacements_apply_in_order() -> None:
    """Swapping two replacements changes the result."""
    one = _replacing(("a", "b"), ("b", "c")).display("a")
    other = _replacing(("b", "c"), ("a", "b")).display("a")

    assert one == "c"
    assert other == "b"


@pytest.mark.parametrize(
    ("search", "title", "expected"),
    [(".", "a.b", "aXb"), ("(", "f(x)", "fXx)"), ("a.c", "abc a.c", "abc X"), ("[x]", "[x]y", "Xy")],
)
def test_the_search_is_a_literal_text(search: str, title: str, expected: str) -> None:
    """A regular expression character in the search matches only itself."""
    assert _replacing((search, "X")).display(title) == expected


@pytest.mark.parametrize("replace", ["\\1", "\\n", "\\g<0>", "a\\"])
def test_the_replacement_is_inserted_literally(replace: str) -> None:
    """A backslash or a group reference typed in the replacement is not interpreted."""
    assert _replacing(("x", replace)).display("<x>") == f"<{replace}>"


def test_every_occurrence_is_replaced() -> None:
    """All the occurrences go, not only the first."""
    assert _replacing(("a", "o")).display("banana A") == "bonono o"


def test_the_result_is_collapsed_and_stripped() -> None:
    """Repeated spaces left by a removal are merged and the ends are trimmed."""
    assert _replacing(("x", "")).display("  a x  b  ") == "a b"


def test_an_empty_result_keeps_the_original_title() -> None:
    """When nothing is left, the original title is shown."""
    assert _replacing(("Anniversaire", "")).display("Anniversaire") == "Anniversaire"
    assert _replacing(("a", " ")).display("aaa") == "aaa"


def test_without_replacement_the_title_is_unchanged() -> None:
    """No replacement: the title is returned as is, inner double spaces included."""
    assert TitleRules().display("  a  b ") == "  a  b "


def test_a_replacement_that_does_not_match_still_collapses_the_spaces() -> None:
    """With at least one replacement the result is always collapsed."""
    assert _replacing(("zzz", "")).display("a   b") == "a b"


def test_growth_is_bounded() -> None:
    """A replacement that makes the title longer cannot go beyond the field cap."""
    long_replacement = "a" * 200

    result = _replacing(("a", long_replacement)).display("a" * EVENT_FIELD_MAX_LEN)

    assert len(result) <= EVENT_FIELD_MAX_LEN
