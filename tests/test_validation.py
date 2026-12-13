"""Tests of the parsing and validation of the options typed in the forms."""

from typing import Any

from custom_components.calendar_nevermiss.const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
    CONF_MISSED_ENABLED,
    CONF_MISSED_EXPIRY_MINUTES,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TIMED_MODE,
    CONF_TITLE_TEXT,
    DAYS_MAX,
    DAYS_MIN,
    FILTER_TEXT_MAX_LEN,
    FORM_SAME_DAY_REMINDER,
    FORM_SAME_DAY_TEXT,
    FORM_START_REMINDER,
    FORM_START_TEXT,
    OFFSET_MAX,
    OFFSET_MIN,
    TEXT_MAX_LEN,
    KindMode,
)
from custom_components.calendar_nevermiss.models import AllDayRule, ReminderRule
from custom_components.calendar_nevermiss.validation import (
    ERROR_DUPLICATE_DAYS,
    ERROR_DUPLICATE_OFFSET,
    ERROR_EMPTY_SEARCH,
    ERROR_EMPTY_TEXT,
    ERROR_FALLBACK_OVERLAP,
    ERROR_INVALID_DAYS,
    ERROR_INVALID_DURATION,
    ERROR_INVALID_EXPIRY,
    ERROR_INVALID_LINE,
    ERROR_INVALID_OFFSET,
    ERROR_INVALID_PATTERN,
    ERROR_INVALID_TEMPLATE,
    ERROR_MISSED_REQUIRES_DAY0,
    ERROR_MISSED_REQUIRES_START,
    ERROR_MISSED_REQUIRES_ZERO,
    ERROR_NO_RECIPIENTS,
    ERROR_NO_REMINDERS,
    ERROR_NOTHING_TO_NOTIFY,
    ERROR_PATTERN_MATCHES_EMPTY,
    ERROR_SAME_DAY_IN_LIST,
    ERROR_START_IN_LIST,
    ERROR_TEXT_TOO_LONG,
    ERROR_UNKNOWN_MARKER,
    FieldError,
    OptionsInvalid,
    _has_start_entry,
    format_all_day_reminders,
    format_days,
    format_duration_minutes,
    format_reminders,
    hide_options,
    parse_all_day_page,
    parse_days,
    parse_duration_minutes,
    parse_expiry_minutes,
    parse_timed_page,
    replacement_options,
    start_rule_text,
    validate_all_day,
    validate_combination,
    validate_general,
    validate_hide,
    validate_missed_enabled,
    validate_replacements,
    validate_texts,
    validate_timed,
)
import pytest

from .helpers import all_day_items, timed_items


def _errors_of(items: Any, parser: Any) -> list[FieldError]:
    """Return the errors a parser raises for the items of a field."""
    with pytest.raises(OptionsInvalid) as raised:
        parser(items)
    return raised.value.errors


def _timed_list(items: Any) -> list[ReminderRule]:
    """Parse a page that holds only the list of timed reminders (the start reminder box is not ticked)."""
    return parse_timed_page({CONF_REMINDERS: items})


def _all_day_list(items: Any) -> list[AllDayRule]:
    """Parse a page that holds only the list of all-day reminders (the same-day reminder box is not ticked)."""
    return parse_all_day_page({CONF_ALL_DAY_REMINDERS: items})


# --- timed reminders -------------------------------------------------------------------------------------------------


def test_timed_page_sorts_by_offset() -> None:
    """Rules come back with offsets ascending, whatever the item order."""
    rules = _timed_list(timed_items(("45", "Late"), ("-15", "Soon"), ("30", "After")))

    assert rules == [ReminderRule(-15, "Soon"), ReminderRule(30, "After"), ReminderRule(45, "Late")]


def test_timed_page_strips_the_text() -> None:
    """The text of a rule loses the whitespace around it, not the one inside."""
    assert _timed_list(timed_items(("5", "  a  b \n"))) == [ReminderRule(5, "a  b")]


def test_timed_page_keeps_a_bar_and_newlines_in_the_text() -> None:
    """The text is a field of its own: a bar or a line break in it is text, not a separator."""
    rules = _timed_list(timed_items(("5", "a | b"), ("-5", "first\nsecond")))

    assert rules == [ReminderRule(-5, "first\nsecond"), ReminderRule(5, "a | b")]


@pytest.mark.parametrize("left", ["no bar | 0", "0 | 0", "|", "abc", "1.5", "1d30", "0x10", "--5", "--"])
def test_timed_page_invalid_duration_is_an_invalid_line(left: str) -> None:
    """A duration that cannot be read is an invalid line, quoted as ``duration | text`` in the placeholder."""
    errors = _errors_of(timed_items((left, "text")), _timed_list)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | text"})]


def test_timed_page_invalid_line_placeholder_is_stripped_and_on_one_line() -> None:
    """The placeholder shows the duration stripped and the text on one line, whitespace collapsed."""
    errors = _errors_of(timed_items(("  abc  ", "first \n  second\t\tthird")), _timed_list)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": "abc | first second third"})]


def test_timed_page_invalid_line_placeholder_is_truncated() -> None:
    """A long invalid item is cut to 60 characters, ending with an ellipsis."""
    errors = _errors_of(timed_items(("x", "y" * 200)), _timed_list)

    line = errors[0].placeholders["line"]
    assert len(line) == 60
    assert line.startswith("x | yyy")
    assert line.endswith("…")


def test_timed_page_invalid_line_placeholder_at_the_limit_is_not_cut() -> None:
    """An item of exactly 60 characters is shown whole."""
    shown = "x | " + "y" * 56

    errors = _errors_of(timed_items(("x", "y" * 56)), _timed_list)

    assert errors[0].placeholders["line"] == shown
    assert len(shown) == 60


@pytest.mark.parametrize(
    ("minutes", "ok", "shown"),
    [
        (-11520, False, "-8d"),
        (-10081, False, "-7d1min"),
        (-10080, True, "-7d"),
        (10080, True, "7d"),
        (10081, False, "7d1min"),
        (11520, False, "8d"),
        (99999, False, "69d10h39"),
    ],
    ids=["8d_before", "7d1min_before", "7d_before", "7d_after", "7d1min_after", "8d_after", "far_after"],
)
def test_timed_page_offset_bounds(minutes: int, ok: bool, shown: str) -> None:
    """Offsets run from 7 days before to 7 days after, both included, in minutes or in the notation the form shows.

    The error shows the value in the notation of the form.
    """
    for left in (str(minutes), shown):
        if ok:
            assert _timed_list(timed_items((left, "x"))) == [ReminderRule(minutes, "x")]
        else:
            assert _errors_of(timed_items((left, "x")), _timed_list) == [
                FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": shown})
            ]


def test_timed_page_duplicate_offset() -> None:
    """The same offset twice is a duplicate, even written differently."""
    errors = _errors_of(timed_items(("5", "a"), ("+5", "b"), ("-5", "c")), _timed_list)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "5min"})]


def test_timed_page_out_of_bounds_is_not_a_duplicate() -> None:
    """A repeated out-of-bounds number is reported as out of bounds each time."""
    errors = _errors_of(timed_items(("99999", "a"), ("99999", "b")), _timed_list)

    assert [error.code for error in errors] == [ERROR_INVALID_OFFSET, ERROR_INVALID_OFFSET]


@pytest.mark.parametrize(
    "items",
    [[], [{}], [{"offset": "", "text": ""}], [{"offset": "  ", "text": "\n"}, {"offset": None, "text": None}]],
    ids=["empty_list", "empty_item", "empty_strings", "blank_items"],
)
def test_timed_page_no_reminders(items: list[dict[str, Any]]) -> None:
    """A field with no item, or only blank items, is an error."""
    assert _errors_of(items, _timed_list) == [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]


def test_timed_page_missed_by_is_unknown_in_a_rule() -> None:
    """Only the missed text may use ``{missed_by}``."""
    errors = _errors_of(timed_items(("5", "{missed_by}")), _timed_list)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "missed_by"})]


def test_timed_page_collects_every_error() -> None:
    """All the errors are reported together, in item order; the valid items do not hide them."""
    items = timed_items(("garbage", "x"), ("-5", "ok"), ("5", "{nope}"), ("-5", "dup"), ("99999", "far"))

    errors = _errors_of(items, _timed_list)

    assert [error.code for error in errors] == [
        ERROR_INVALID_LINE,
        ERROR_UNKNOWN_MARKER,
        ERROR_DUPLICATE_OFFSET,
        ERROR_INVALID_OFFSET,
    ]


def test_options_invalid_message() -> None:
    """The exception message lists the field and the code of every error."""
    with pytest.raises(OptionsInvalid, match="reminders: invalid_line, reminders: unknown_marker"):
        _timed_list(timed_items(("garbage", "x"), ("5", "{nope}")))


def test_field_error_default_placeholders_are_not_shared() -> None:
    """Each error has its own placeholders dictionary."""
    first = FieldError("a", "b")
    second = FieldError("a", "b")
    first.placeholders["x"] = "1"

    assert not second.placeholders


# --- what an object selector may submit -------------------------------------------------------------------------------

PARSERS = [(_timed_list, CONF_REMINDERS, "offset"), (_all_day_list, CONF_ALL_DAY_REMINDERS, "days")]
ANY_ITEM = "1"  # a duration that is valid in both lists (a duration of 0 is refused in a list)
PARSER_IDS = ["timed", "all_day"]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
@pytest.mark.parametrize(
    "value",
    [None, "", "1 | text", 5, {"offset": "1", "days": "1", "text": "x"}, ("a",), {"a", "b"}],
    ids=["none", "empty_string", "string", "number", "single_mapping", "tuple", "set"],
)
def test_a_value_that_is_not_a_list_is_no_item(parser: Any, field: str, key: str, value: Any) -> None:
    """Anything but a list (absent, a string, one mapping...) reads as an empty field."""
    assert _errors_of(value, parser) == [FieldError(field, ERROR_NO_REMINDERS)]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
@pytest.mark.parametrize(
    "item",
    ["1 | text", 5, None, ["1", "text"], ("1", "text"), True],
    ids=["string", "number", "none", "list", "tuple", "bool"],
)
def test_an_item_that_is_not_a_mapping_is_skipped(parser: Any, field: str, key: str, item: Any) -> None:
    """An item that is not a mapping is left out: alone it leaves the field empty, beside a valid one it is ignored."""
    assert _errors_of([item], parser) == [FieldError(field, ERROR_NO_REMINDERS)]
    assert len(parser([item, {key: ANY_ITEM, "text": "x"}, item])) == 1


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        ("   ", ERROR_EMPTY_TEXT, {}),
        ("", ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{event_name", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["blank", "empty", "too_long", "unknown_marker", "invalid_template"],
)
def test_the_text_of_an_item_is_checked_on_the_field_of_its_kind(
    parser: Any, field: str, key: str, text: str, code: str, placeholders: dict[str, str]
) -> None:
    """The text of an item must be non-empty, short enough and a valid template, whatever the kind of reminder."""
    assert _errors_of([{key: ANY_ITEM, "text": text}], parser) == [FieldError(field, code, placeholders)]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_a_text_at_the_length_limit_is_valid(parser: Any, field: str, key: str) -> None:
    """A text of exactly ``TEXT_MAX_LEN`` characters is accepted."""
    assert parser([{key: ANY_ITEM, "text": "x" * TEXT_MAX_LEN}])[0].text == "x" * TEXT_MAX_LEN


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_an_item_with_neither_a_duration_nor_a_text_is_skipped(parser: Any, field: str, key: str) -> None:
    """A blank item (empty, whitespace, ``None``) is left out like a blank line, even between valid ones."""
    items = [
        {key: "1", "text": "a"},
        {},
        {key: "", "text": ""},
        {key: "  ", "text": " \n "},
        {key: None, "text": None},
        {key: "2", "text": "b"},
    ]

    assert sorted(rule.text for rule in parser(items)) == ["a", "b"]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_a_text_without_a_duration_is_an_invalid_line(parser: Any, field: str, key: str) -> None:
    """A text alone (the duration missing, empty, blank or ``None``) is an invalid line, quoted with no duration."""
    expected = [FieldError(field, ERROR_INVALID_LINE, {"line": " | hello"})]

    for duration in ({}, {key: ""}, {key: "  "}, {key: None}):
        assert _errors_of([{**duration, "text": "hello"}], parser) == expected


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_a_valid_duration_without_a_text_is_an_empty_text(parser: Any, field: str, key: str) -> None:
    """A valid duration with a missing, ``None``, empty or blank text is ``empty_text``, not an invalid line."""
    expected = [FieldError(field, ERROR_EMPTY_TEXT)]

    for text in ({}, {"text": None}, {"text": ""}, {"text": "  \n "}):
        assert _errors_of([{key: "1", **text}], parser) == expected


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_an_invalid_duration_without_a_text_is_an_invalid_line(parser: Any, field: str, key: str) -> None:
    """An unreadable duration is reported as an invalid line whether or not the text is there."""
    assert _errors_of([{key: "abc"}], parser) == [FieldError(field, ERROR_INVALID_LINE, {"line": "abc | "})]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_values_that_are_not_strings_are_read_as_their_text(parser: Any, field: str, key: str) -> None:
    """A number in an item is read as its text (the selector sends strings, but the parser does not rely on it)."""
    rules = parser([{key: 2, "text": 7}])

    assert [(getattr(rule, key), rule.text) for rule in rules] == [(2, "7")]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_extra_keys_of_an_item_are_ignored(parser: Any, field: str, key: str) -> None:
    """Only the duration and the text of an item count."""
    assert len(parser([{key: ANY_ITEM, "text": "x", "other": "y"}])) == 1


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_the_other_kind_of_duration_key_is_not_read(parser: Any, field: str, key: str) -> None:
    """An item written for the other field (``days`` in the timed field, ``offset`` in the all-day one) has no duration."""
    other = "days" if key == "offset" else "offset"

    assert _errors_of([{other: ANY_ITEM, "text": "x"}], parser) == [
        FieldError(field, ERROR_INVALID_LINE, {"line": " | x"})
    ]


@pytest.mark.parametrize(
    ("left", "minutes"),
    [
        # The examples of the owner's specification.
        ("-15 min", -15),
        ("15min", 15),
        ("2h", 120),
        ("2 h", 120),
        ("4h35", 275),
        ("4 h 35", 275),
        ("6d", 8640),
        ("6 d", 8640),
        ("1d2h", 1560),
        ("1 d 2 h 30", 1590),
        ("-1d12h", -2160),
        # A bare number is minutes; the sign is optional.
        ("15", 15),
        ("-15", -15),
        ("+15", 15),
        ("0", 0),
        ("-0", 0),
        ("007", 7),
        # Whitespace anywhere, any case.
        ("  - 1 D 2 H 30 MIN ", -1590),
        ("1\td\t2h", 1560),
        ("15 MIN", 15),
        ("+ 2 H", 120),
        # Minutes after hours: bare, with ``min``, one or two digits.
        ("4h35min", 275),
        ("4h5", 245),
        ("4h05", 245),
        ("0h15", 15),
        ("1h60", 120),
        ("1d2h5min", 1565),
        ("1d2h05", 1565),
        # Minutes after days need ``min``.
        ("1d5min", 1445),
        ("2h5min", 125),
        # Zero in every unit.
        ("0min", 0),
        ("0h", 0),
        ("0d", 0),
        ("0j", 0),
        # ``j`` (jour) is a synonym of ``d``.
        ("6j", 8640),
        ("1j2h", 1560),
        ("2 j", 2880),
        ("1J", 1440),
        ("-1 j 12 h", -2160),
        # The longest numbers read (the bounds are checked later).
        ("9" * 18, int("9" * 18)),
        ("9" * 18 + "min", int("9" * 18)),
    ],
)
def test_parse_duration_minutes_accepted_forms(left: str, minutes: int) -> None:
    """Every notation of the duration syntax gives its value in minutes."""
    assert parse_duration_minutes(left) == minutes


@pytest.mark.parametrize(
    "left",
    [
        "1d30",
        "35min4h",
        "h",
        "d",
        "j",
        "min",
        "",
        "   ",
        "-",
        "+",
        "+-5",
        "-+5",
        "--5",
        "1.5h",
        "1,5h",
        "15m",
        "m",
        "jour",
        "2jours",
        "2 days",
        "1d2",
        "1h2h",
        "2h1d",
        "5min1d",
        "1d 2 min 3",
        "abc",
        "0x10",
        "1_0",
        "٣",
        "9" * 19,
        "9" * 19 + "min",
        "9" * 19 + "h",
        "9" * 19 + "d",
        "1d" + "9" * 19 + "h",
    ],
)
def test_parse_duration_minutes_refused_forms(left: str) -> None:
    """Anything outside the syntax is not a duration, and a number of 19 digits or more never reaches ``int``."""
    assert parse_duration_minutes(left) is None


@pytest.mark.parametrize(("left", "days"), [("2", 2), ("2d", 2), ("2j", 2), ("-1 D", -1), ("+3", 3), ("0", 0)])
def test_parse_days_accepted_forms(left: str, days: int) -> None:
    """A day count is a bare number or ``<n>d``, signed or not; the bounds are not checked here."""
    assert parse_days(left) == days


@pytest.mark.parametrize("left", ["", "-", "d", "j", "2h", "5min", "1d2h", "1.5d", "2days", "9" * 19, "9" * 19 + "d"])
def test_parse_days_refused_forms(left: str) -> None:
    """Hours, minutes, words and numbers of 19 digits or more are not day counts."""
    assert parse_days(left) is None


def test_timed_page_mixed_notations_sorted_by_minutes() -> None:
    """Items in several notations are sorted on the value in minutes."""
    items = timed_items(("1d", "a"), ("1", "b"), ("-1d12h", "c"), ("2h", "d"), ("-15 min", "e"), ("4h35", "f"))

    rules = _timed_list(items)

    assert [rule.offset for rule in rules] == [-2160, -15, 1, 120, 275, 1440]
    assert [rule.text for rule in rules] == ["c", "e", "b", "d", "f", "a"]


def test_timed_page_huge_number_is_unreadable_not_out_of_bounds() -> None:
    """A number of 19 digits is an invalid line (never an exception), unlike 18 digits, which is out of bounds."""
    assert _errors_of(timed_items(("9" * 19, "x")), _timed_list) == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": f"{'9' * 19} | x"})
    ]
    errors = _errors_of(timed_items(("9" * 18, "x")), _timed_list)
    assert [error.code for error in errors] == [ERROR_INVALID_OFFSET]


@pytest.mark.parametrize(
    ("lefts", "shown"),
    [
        (("15min", "0h15"), "15min"),
        (("2h", "1h60"), "2h"),
        (("1d", "1j"), "1d"),
        (("1440", "1d"), "1d"),
        (("15", "+15min"), "15min"),
        (("-15", "- 15 min"), "-15min"),
    ],
)
def test_timed_page_duplicates_across_notations(lefts: tuple[str, str], shown: str) -> None:
    """The same value in minutes written two ways is a duplicate, shown in the canonical notation."""
    items = timed_items((lefts[0], "a"), (lefts[1], "b"))

    assert _errors_of(items, _timed_list) == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": shown})]


@pytest.mark.parametrize(
    ("minutes", "text"),
    [
        (-15, "-15min"),
        (0, "0"),
        (120, "2h"),
        (125, "2h05"),
        (245, "4h05"),
        (275, "4h35"),
        (8640, "6d"),
        (1500, "1d1h"),
        (1505, "1d1h05"),
        (1470, "1d30min"),
        (1445, "1d5min"),
        (-10080, "-7d"),
        (30, "30min"),
        (1, "1min"),
        (-1, "-1min"),
        (59, "59min"),
        (60, "1h"),
        (-90, "-1h30"),
        (10080, "7d"),
    ],
)
def test_format_duration_minutes_canonical_form(minutes: int, text: str) -> None:
    """The form writes the compact canonical notation: sign ``-`` only, largest exact units, two-digit minutes after ``h``."""
    assert format_duration_minutes(minutes) == text


@pytest.mark.parametrize(("days", "text"), [(2, "2d"), (0, "0"), (1, "1d"), (7, "7d"), (60, "60d"), (-1, "-1d")])
def test_format_days_canonical_form(days: int, text: str) -> None:
    """All-day counts are written ``<n>d``, and ``0`` for zero."""
    assert format_days(days) == text


def test_format_duration_minutes_round_trip_on_the_whole_range() -> None:
    """Reading what the form writes gives back the stored value, for every offset the options accept."""
    for minutes in range(OFFSET_MIN, OFFSET_MAX + 1):
        text = format_duration_minutes(minutes)
        assert parse_duration_minutes(text) == minutes, text


def test_format_days_round_trip_on_the_whole_range() -> None:
    """Reading what the form writes gives back the stored value, for every day count the options accept."""
    for days in range(DAYS_MIN, DAYS_MAX + 1):
        text = format_days(days)
        assert parse_days(text) == days, text


def test_bounds_are_seven_days_on_both_sides() -> None:
    """The documented limits: timed offsets from -7 to +7 days (in minutes), all-day reminders from 0 to 7 days."""
    assert (OFFSET_MIN, OFFSET_MAX) == (-7 * 1440, 7 * 1440)
    assert (DAYS_MIN, DAYS_MAX) == (0, 7)


# --- all-day reminders -----------------------------------------------------------------------------------------------


def test_all_day_page_sorts_by_days_descending() -> None:
    """The farthest reminder comes first."""
    rules = _all_day_list(all_day_items(("3", "in three days"), ("2", "in two days"), ("1", "tomorrow")))

    assert rules == [AllDayRule(3, "in three days"), AllDayRule(2, "in two days"), AllDayRule(1, "tomorrow")]


@pytest.mark.parametrize(
    ("days", "ok", "other_notations"),
    [(-1, False, ()), (1, True, ()), (7, True, ("7j", "7 D")), (8, False, ("8j",)), (61, False, ())],
    ids=["minus_1d", "1d", "7d", "8d", "61d"],
)
def test_all_day_page_bounds(days: int, ok: bool, other_notations: tuple[str, ...]) -> None:
    """Days run from 1 to 7 in the list (0 is the box), both included, written as a number, ``<n>d`` or ``<n>j``.

    The error shows the value in the canonical notation.
    """
    for left in (str(days), f"{days}d", *other_notations):
        if ok:
            assert _all_day_list(all_day_items((left, "x"))) == [AllDayRule(days, "x")]
        else:
            assert _errors_of(all_day_items((left, "x")), _all_day_list) == [
                FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": f"{days}d"})
            ]


def test_all_day_page_other_errors() -> None:
    """Duplicates, an empty field and a bad item carry the code of the all-day field."""
    assert _errors_of(all_day_items(("1", "a"), ("1", "b")), _all_day_list) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_DUPLICATE_DAYS, {"value": "1d"})
    ]
    assert _errors_of([], _all_day_list) == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]
    assert _errors_of(all_day_items(("tomorrow", "x")), _all_day_list) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": "tomorrow | x"})
    ]


@pytest.mark.parametrize(
    ("left", "days"),
    [
        ("2", 2),
        ("2d", 2),
        ("2j", 2),
        ("2 J", 2),
        ("2 D", 2),
        ("+1", 1),
        ("+1d", 1),
        ("007d", 7),
        ("  3  d  ", 3),
    ],
)
def test_all_day_page_accepted_forms(left: str, days: int) -> None:
    """A day count is a bare number or ``<n>d`` (``j`` too), with any spaces and case, and an optional ``+``."""
    assert _all_day_list(all_day_items((left, "x"))) == [AllDayRule(days, "x")]


@pytest.mark.parametrize(
    "left", ["2h", "5min", "1d2h", "1d2h30", "4h35", "2h5", "d", "j", "-", "1.5d", "2days", "2 jours"]
)
def test_all_day_page_refuses_hours_and_minutes(left: str) -> None:
    """Hours, minutes and anything else than days make an unreadable item, quoted in the placeholder."""
    assert _errors_of(all_day_items((left, "x")), _all_day_list) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | x"})
    ]


@pytest.mark.parametrize("lefts", [("1", "1d"), ("1d", "1j"), ("1j", "+1"), ("2", "2d")])
def test_all_day_page_duplicates_across_notations(lefts: tuple[str, str]) -> None:
    """The same number of days in two notations is a duplicate."""
    errors = _errors_of(all_day_items((lefts[0], "a"), (lefts[1], "b")), _all_day_list)

    assert [error.code for error in errors] == [ERROR_DUPLICATE_DAYS]


# --- formatting and round trip ---------------------------------------------------------------------------------------


def test_format_reminders_canonical_order() -> None:
    """Stored rules become items ascending by offset, with the compact duration; malformed ones and the start rule are skipped."""
    rules = [
        {"offset": 0, "text": "Now"},
        {"offset": -15, "text": "Soon"},
        {"offset": "5", "text": "bad"},
        {"offset": True, "text": "bad"},
        {"offset": 7, "text": 3},
        {"text": "no offset"},
        {"offset": 8},
        {"offset": 245, "text": "Later"},
    ]

    assert format_reminders(rules) == [
        {"offset": "-15min", "text": "Soon"},
        {"offset": "4h05", "text": "Later"},
    ]


def test_format_all_day_reminders_canonical_order() -> None:
    """Stored all-day rules become items with the largest number of days first; malformed ones and day 0 are skipped."""
    rules = [
        {"days": 0, "text": "Today"},
        {"days": 2, "text": "Later"},
        {"days": 1, "text": "Tomorrow"},
        {"days": "1", "text": "bad"},
        {"days": False, "text": "bad"},
        {"days": 3, "text": None},
        {"offset": 3, "text": "wrong key"},
    ]

    assert format_all_day_reminders(rules) == [
        {"days": "2d", "text": "Later"},
        {"days": "1d", "text": "Tomorrow"},
    ]


def test_format_of_nothing_is_an_empty_list() -> None:
    """No rule gives no item, from a list or any iterable."""
    assert format_reminders([]) == []
    assert format_all_day_reminders(iter(())) == []
    assert format_reminders([{"text": "x"}]) == []


def test_format_items_have_only_the_duration_and_the_text() -> None:
    """An item holds exactly the two fields of the object selector, both strings."""
    (timed,) = format_reminders([{"offset": -5, "text": "t", "extra": 1}])
    (all_day,) = format_all_day_reminders([{"days": 1, "text": "t", "extra": 1}])

    assert timed == {"offset": "-5min", "text": "t"}
    assert all_day == {"days": "1d", "text": "t"}


def test_format_reminders_reads_any_iterable_of_mappings() -> None:
    """The rules may come from a generator."""
    rules = ({"offset": minutes, "text": str(minutes)} for minutes in (30, -30))

    assert [item["offset"] for item in format_reminders(rules)] == ["-30min", "30min"]


def test_reminders_round_trip_on_the_whole_range() -> None:
    """One item written by the form is read back to the same stored rule, for every offset the options accept."""
    for minutes in range(OFFSET_MIN, OFFSET_MAX + 1):
        if minutes == 0:
            continue  # the start reminder is set by the box, see the round trip of the whole page below
        stored = [{"offset": minutes, "text": "t"}]
        rules = _timed_list(format_reminders(stored))
        assert [{"offset": rule.offset, "text": rule.text} for rule in rules] == stored, minutes


def test_all_day_reminders_round_trip_on_the_whole_range() -> None:
    """One all-day item written by the form is read back to the same stored rule, for every accepted day count."""
    for days in range(DAYS_MIN + 1, DAYS_MAX + 1):  # 0 days is set by the box, see the round trip of the page below
        stored = [{"days": days, "text": "t"}]
        rules = _all_day_list(format_all_day_reminders(stored))
        assert [{"days": rule.days, "text": rule.text} for rule in rules] == stored, days


# --- validate_general ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "user_input",
    [
        {
            CONF_RECIPIENTS: ["notify.alice", "notify.bob"],
            CONF_FALLBACK_RECIPIENTS: ["notify.carol"],
            CONF_EXPIRY_MINUTES: "30min",
            CONF_MISSED_EXPIRY_MINUTES: "1d",
        },
        {CONF_RECIPIENTS: ["notify.mobile_app_2", "notify.a1"], CONF_FALLBACK_RECIPIENTS: ["notify.x"]},
        {CONF_RECIPIENTS: ["notify.alice", "a-b.c d"], CONF_FALLBACK_RECIPIENTS: ["notify.carol"]},
        {CONF_RECIPIENTS: ["notify.alice"], CONF_FALLBACK_RECIPIENTS: ["Notify.Alice", "alice"]},
    ],
    ids=["recipients_and_expiries", "entity_ids", "values_are_not_checked", "overlap_is_on_exact_ids"],
)
def test_validate_general_ok(user_input: dict[str, Any]) -> None:
    """Recipients and expiries give no error: the entity selector checks the ids, not the validation."""
    assert not validate_general(user_input)


@pytest.mark.parametrize(
    "user_input",
    [
        {},
        {CONF_RECIPIENTS: []},
        {CONF_RECIPIENTS: "notify.alice"},
        {CONF_RECIPIENTS: None},
        {CONF_RECIPIENTS: [""]},
        {CONF_RECIPIENTS: ["", 3]},
        {CONF_FALLBACK_RECIPIENTS: ["notify.carol"]},
    ],
    ids=["absent", "empty_list", "not_a_list", "none", "empty_name", "no_string", "fallback_only"],
)
def test_validate_general_no_recipients(user_input: dict[str, Any]) -> None:
    """Without a usable list of recipients there is one ``no_recipients`` error, before any overlap is looked at.

    A valid fallback does not change it, and the expiry fields are optional.
    """
    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


def test_validate_general_fallback_overlap() -> None:
    """A fallback recipient that is also a recipient is an error, once per entity, on the exact ids."""
    user_input = {
        CONF_RECIPIENTS: ["notify.alice", "notify.bob"],
        CONF_FALLBACK_RECIPIENTS: ["notify.alice", "Notify.Alice", "notify.carol", "notify.bob", "notify.alice"],
    }

    assert validate_general(user_input) == [
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "notify.alice"}),
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "notify.bob"}),
    ]


def test_validate_general_no_recipients_hides_the_overlap() -> None:
    """With no recipient there is nothing to overlap with: only ``no_recipients`` is reported."""
    user_input = {CONF_RECIPIENTS: [], CONF_FALLBACK_RECIPIENTS: ["notify.alice", "notify.alice"]}

    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


EXPIRY_BOUNDS = {"min": "6min", "max": "7d"}


@pytest.mark.parametrize(
    ("text", "minutes"),
    [
        ("15min", 15),
        ("2h", 120),
        ("1h30", 90),
        ("1d", 1440),
        ("1j", 1440),
        ("1d2h", 1560),
        ("1h30min", 90),
        ("  2 H  ", 120),
        (" 1 h 30 ", 90),
        ("15 MIN", 15),
        ("1 J", 1440),
        ("\t6min\n", 6),
        ("0min", 0),
        ("0h", 0),
    ],
)
def test_parse_expiry_minutes_valid(text: str, minutes: int) -> None:
    """An expiry reads like a reminder offset: units, spaces and case are free; the bounds are not checked here."""
    assert parse_expiry_minutes(text) == minutes


@pytest.mark.parametrize(
    "value",
    [
        "15",
        "0",
        "007",
        "+15min",
        "-15min",
        "-2h",
        "+1d",
        "-5",
        "",
        "   ",
        "abc",
        "1.5h",
        "15 minutes",
        "1h30x",
        None,
        15,
        0.5,
        True,
        ["15min"],
    ],
)
def test_parse_expiry_minutes_refused(value: Any) -> None:
    """A bare number, a sign, an empty value, a value that is not text and unreadable text give None."""
    assert parse_expiry_minutes(value) is None


@pytest.mark.parametrize(
    "value", ["6min", "30min", "2h", "1h30", "1d", "1j", "7d", "7 D", "10080min", "168h", "6 MIN", "6d23h59"]
)
def test_validate_general_expiry_ok(value: str) -> None:
    """An expiry field accepts 6 minutes to 7 days, inclusive, in any notation (both fields share one check)."""
    assert not validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: value})


@pytest.mark.parametrize("value", ["5min", "0min", "0h", "0d", "8d", "7d1min", "169h", "10081min", "99d"])
def test_validate_general_expiry_out_of_bounds(value: str) -> None:
    """A readable duration outside 6 minutes to 7 days is ``invalid_expiry``, with the bounds as placeholders."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: value})

    assert errors == [FieldError(CONF_EXPIRY_MINUTES, ERROR_INVALID_EXPIRY, EXPIRY_BOUNDS)]


@pytest.mark.parametrize(
    "value", ["15", "30", "0", "-15min", "+15min", "-1d", "", "   ", "abc", "1.5h", "1x", None, 30, 0.5, True]
)
def test_validate_general_expiry_unreadable(value: Any) -> None:
    """A bare number, a sign, an empty value or any other unreadable value is ``invalid_duration`` (no placeholder)."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: value})

    assert errors == [FieldError(CONF_EXPIRY_MINUTES, ERROR_INVALID_DURATION)]
    assert not errors[0].placeholders


def test_validate_general_expiry_fields_are_optional() -> None:
    """An expiry field that is absent from the submitted values is not checked."""
    assert not validate_general({CONF_RECIPIENTS: ["alice"]})
    assert not validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: "30min"})
    assert not validate_general({CONF_RECIPIENTS: ["alice"], CONF_MISSED_EXPIRY_MINUTES: "1d"})


def test_validate_general_reports_both_expiry_fields() -> None:
    """Each wrong expiry field has its own error, whatever its kind."""
    errors = validate_general(
        {CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: "5min", CONF_MISSED_EXPIRY_MINUTES: "30"}
    )

    assert errors == [
        FieldError(CONF_EXPIRY_MINUTES, ERROR_INVALID_EXPIRY, EXPIRY_BOUNDS),
        FieldError(CONF_MISSED_EXPIRY_MINUTES, ERROR_INVALID_DURATION),
    ]


def test_validate_general_expiry_errors_come_after_the_recipient_errors() -> None:
    """The recipient errors and the expiry errors are all reported in one call, recipients first."""
    errors = validate_general({CONF_EXPIRY_MINUTES: "x"})

    assert [error.field for error in errors] == [CONF_RECIPIENTS, CONF_EXPIRY_MINUTES]


# --- validate_timed and validate_all_day -----------------------------------------------------------------------------

TIMED = timed_items(("-15", "before"))
ALL_DAY = all_day_items(("1", "tomorrow"))
NOTIFY = KindMode.NOTIFY
IGNORE = KindMode.IGNORE


def _timed_input(reminders: Any = TIMED, mode: Any = NOTIFY, *, box: Any = True, text: Any = "start") -> dict[str, Any]:
    """Return the submitted values of the timed events form (the start reminder box ticked by default)."""
    return {CONF_TIMED_MODE: mode, CONF_REMINDERS: reminders, FORM_START_REMINDER: box, FORM_START_TEXT: text}


def _all_day_input(
    all_day: Any = ALL_DAY, mode: Any = NOTIFY, *, box: Any = True, text: Any = "today"
) -> dict[str, Any]:
    """Return the submitted values of the all-day events form (the same-day reminder box ticked by default)."""
    return {
        CONF_ALL_DAY_MODE: mode,
        CONF_ALL_DAY_REMINDERS: all_day,
        FORM_SAME_DAY_REMINDER: box,
        FORM_SAME_DAY_TEXT: text,
    }


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ok(missed_enabled: bool) -> None:
    """A list and a ticked start box are valid whether notices are enabled or not."""
    assert not validate_timed(_timed_input(), missed_enabled, all_day_mode=NOTIFY)


def test_validate_timed_missed_requires_the_start_box() -> None:
    """With notices enabled, the start reminder box must be ticked: the error is on the box."""
    errors = validate_timed(_timed_input(box=False), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]


def test_validate_timed_missed_disabled_needs_no_start_box() -> None:
    """Without notices, the box may stay unticked."""
    assert not validate_timed(_timed_input(box=False), missed_enabled=False, all_day_mode=NOTIFY)


def test_validate_timed_ignored_without_the_field() -> None:
    """The reminders field may be absent altogether when timed events are ignored."""
    assert not validate_timed({CONF_TIMED_MODE: "ignore"}, missed_enabled=True, all_day_mode=NOTIFY)


@pytest.mark.parametrize(
    "reminders", [[], None, "", [{"offset": "", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_timed_empty_list_with_the_box_is_valid(reminders: Any) -> None:
    """An empty or absent list is fine when the start reminder box is ticked: no ``no_reminders``."""
    assert not validate_timed(_timed_input(reminders), missed_enabled=True, all_day_mode=NOTIFY)


@pytest.mark.parametrize(
    "reminders", [[], None, "", [{"offset": "", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_timed_empty_list_without_the_box(reminders: Any) -> None:
    """An empty list and an unticked box: ``no_reminders`` on the list, together with the missed error on the box."""
    errors = validate_timed(_timed_input(reminders, box=False), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [
        FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS),
        FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START),
    ]
    only = validate_timed({CONF_TIMED_MODE: "notify"}, missed_enabled=False, all_day_mode=NOTIFY)
    assert only == [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_timed_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the page is checked."""
    assert validate_timed({CONF_REMINDERS: []}, missed_enabled=False, all_day_mode=NOTIFY) == [
        FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)
    ]


def test_validate_timed_item_errors_come_with_the_missed_rule() -> None:
    """Item errors are returned alongside the missed rule of the unticked box."""
    errors = validate_timed(
        _timed_input(timed_items(("bad", "x"), ("-5", "x")), box=False), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert [(error.field, error.code) for error in errors] == [
        (CONF_REMINDERS, ERROR_INVALID_LINE),
        (FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START),
    ]


@pytest.mark.parametrize("left", ["15min", "1h", "-1d"])
def test_validate_timed_a_list_item_does_not_satisfy_the_start_rule(left: str) -> None:
    """Only the box is the start reminder: a duration in the list never satisfies the requirement."""
    errors = validate_timed(_timed_input(timed_items((left, "x")), box=False), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]


@pytest.mark.parametrize("box", [False, None])
def test_validate_timed_an_unticked_box_ignores_its_text(box: Any) -> None:
    """The text of an unticked box is not checked, whatever it holds."""
    for text in ("", "   ", "x" * (TEXT_MAX_LEN + 1), "{nope}", "{", None):
        assert not validate_timed(_timed_input(box=box, text=text), missed_enabled=False, all_day_mode=NOTIFY)


def test_validate_timed_an_absent_box_is_unticked() -> None:
    """A page without the box key reads as unticked: the missed rule applies."""
    user_input = {CONF_TIMED_MODE: "notify", CONF_REMINDERS: TIMED, FORM_START_TEXT: "start"}

    errors = validate_timed(user_input, missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]


@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        ("   ", ERROR_EMPTY_TEXT, {}),
        (None, ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{missed_by}", ERROR_UNKNOWN_MARKER, {"marker": "missed_by"}),
        ("{", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["blank", "none", "too_long", "unknown_marker", "missed_by", "invalid_template"],
)
def test_validate_timed_a_wrong_start_text_is_on_the_text_field(
    text: Any, code: str, placeholders: dict[str, str]
) -> None:
    """A ticked box with a wrong text gives the text error on the text field, and no missed error (the box is ticked)."""
    errors = validate_timed(_timed_input(text=text), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(FORM_START_TEXT, code, placeholders)]


def test_validate_timed_duration_errors_use_the_readable_value() -> None:
    """Out-of-bounds and duplicate offsets are shown in the notation of the form."""
    errors = validate_timed(
        _timed_input(timed_items(("8d", "a"), ("5", "b"), ("5min", "c"))), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert errors == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": "8d"}),
        FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "5min"}),
    ]


def test_validate_timed_text_errors_are_on_the_reminders_field() -> None:
    """A wrong text in a list item is reported on the reminders field, with the placeholders of the error."""
    errors = validate_timed(_timed_input(timed_items(("5", "{nope}"))), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "nope"})]


def test_validate_timed_a_zero_in_the_list_is_refused_even_with_the_box() -> None:
    """The start reminder is not a list item: a 0 in the list is an error whether or not the box is ticked."""
    for box in (True, False):
        errors = validate_timed(
            _timed_input(timed_items(("0", "x")), box=box), missed_enabled=False, all_day_mode=NOTIFY
        )
        assert errors == [FieldError(CONF_REMINDERS, ERROR_START_IN_LIST)]


@pytest.mark.parametrize("kind", ["timed", "all_day"])
@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
@pytest.mark.parametrize("box", [True, False, None], ids=["ticked", "unticked", "none"])
@pytest.mark.parametrize(
    "reminders",
    [
        {"timed": timed_items(("garbage", "x")), "all_day": all_day_items(("garbage", "x"))},
        {"timed": [], "all_day": []},
        {"timed": None, "all_day": None},
        {"timed": "garbage", "all_day": "garbage"},
        {"timed": timed_items(("-15", "x")), "all_day": all_day_items(("1", "x"))},
        {"timed": timed_items(("0", "x")), "all_day": all_day_items(("0", "x"))},
        {"timed": timed_items(("bad", "x"), ("-5", "x")), "all_day": all_day_items(("99", "x"))},
        {"timed": [5], "all_day": [5]},
    ],
    ids=["garbage", "empty", "none", "string", "no_start_step", "zero_in_list", "invalid_items", "not_a_mapping"],
)
def test_validate_ignored_kind_skips_parsing_and_the_start_rule(
    kind: str, mode: Any, box: Any, reminders: dict[str, Any]
) -> None:
    """An ignored kind (the other one notified) is neither parsed nor held to the start rule, whatever the box says."""
    text = "{nope}"
    if kind == "timed":
        user_input = _timed_input(reminders[kind], mode, box=box, text=text)
        assert not validate_timed(user_input, missed_enabled=True, all_day_mode=NOTIFY)
    else:
        user_input = _all_day_input(reminders[kind], mode, box=box, text=text)
        assert not validate_all_day(user_input, missed_enabled=True, timed_mode=NOTIFY)


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_all_day_ok(timed_mode: KindMode, missed_enabled: bool) -> None:
    """A list and a ticked same-day box are valid, whatever the mode of the timed events."""
    assert not validate_all_day(_all_day_input(), missed_enabled, timed_mode)


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
def test_validate_all_day_missed_requires_the_same_day_box(timed_mode: KindMode) -> None:
    """With notices enabled and all-day events notified, the same-day box must be ticked: the error is on the box."""
    items = all_day_items(("2", "in two"), ("1", "tomorrow"))

    errors = validate_all_day(_all_day_input(items, box=False), missed_enabled=True, timed_mode=timed_mode)

    assert errors == [FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)]


def test_validate_all_day_missed_disabled_needs_no_same_day_box() -> None:
    """Without notices, the box may stay unticked."""
    assert not validate_all_day(_all_day_input(box=False), missed_enabled=False, timed_mode=NOTIFY)


@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
def test_validate_all_day_both_ignored_is_nothing_to_notify(mode: Any) -> None:
    """Ignoring both kinds is refused on the mode field of the all-day page, and only the mode is reported."""
    garbage = all_day_items(("garbage", "x"))

    errors = validate_all_day(_all_day_input(garbage, mode, box=False), missed_enabled=True, timed_mode=IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]


@pytest.mark.parametrize(
    "all_day", [[], None, "", [{"days": " ", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_all_day_empty_list_with_the_box_is_valid(all_day: Any) -> None:
    """An empty all-day list is fine when the same-day box is ticked."""
    assert not validate_all_day(_all_day_input(all_day), missed_enabled=True, timed_mode=NOTIFY)


@pytest.mark.parametrize(
    "all_day", [[], None, "", [{"days": " ", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_all_day_empty_list_without_the_box(all_day: Any) -> None:
    """An empty list and an unticked box: ``no_reminders`` on the list, with the missed error on the box."""
    errors = validate_all_day(_all_day_input(all_day, box=False), missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS),
        FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0),
    ]
    only = validate_all_day(_all_day_input(all_day, box=False), missed_enabled=False, timed_mode=NOTIFY)
    assert only == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the all-day page is checked."""
    errors = validate_all_day({CONF_ALL_DAY_REMINDERS: []}, missed_enabled=False, timed_mode=IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_string_mode_is_notify() -> None:
    """The mode may be the plain string stored in the entry."""
    errors = validate_all_day(_all_day_input([], "notify", box=False), missed_enabled=False, timed_mode=NOTIFY)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_item_errors_come_with_the_missed_rule() -> None:
    """Item errors are returned, alongside the missed rule of the unticked box."""
    errors = validate_all_day(
        _all_day_input(all_day_items(("99", "x"), ("2", "y")), box=False), missed_enabled=True, timed_mode=NOTIFY
    )

    assert [(error.field, error.code) for error in errors] == [
        (CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS),
        (FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0),
    ]


@pytest.mark.parametrize("box", [False, None])
def test_validate_all_day_an_unticked_box_ignores_its_text(box: Any) -> None:
    """The text of an unticked box is not checked, whatever it holds."""
    for text in ("", "   ", "x" * (TEXT_MAX_LEN + 1), "{nope}", "{", None):
        assert not validate_all_day(_all_day_input(box=box, text=text), missed_enabled=False, timed_mode=NOTIFY)


def test_validate_all_day_an_absent_box_is_unticked() -> None:
    """A page without the box key reads as unticked: the missed rule applies."""
    user_input = {CONF_ALL_DAY_MODE: "notify", CONF_ALL_DAY_REMINDERS: ALL_DAY, FORM_SAME_DAY_TEXT: "today"}

    errors = validate_all_day(user_input, missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)]


@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        ("   ", ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["blank", "too_long", "unknown_marker", "invalid_template"],
)
def test_validate_all_day_a_wrong_same_day_text_is_on_the_text_field(
    text: Any, code: str, placeholders: dict[str, str]
) -> None:
    """A ticked box with a wrong text gives the text error on the text field, and no missed error."""
    errors = validate_all_day(_all_day_input(text=text), missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [FieldError(FORM_SAME_DAY_TEXT, code, placeholders)]


@pytest.mark.parametrize("left", ["0", "0d", "0j", "-0"])
def test_validate_all_day_a_zero_in_the_list_is_refused_even_with_the_box(left: str) -> None:
    """A 0 in the all-day list is an error whether or not the box is ticked (never ``invalid_days``)."""
    for box in (True, False):
        errors = validate_all_day(
            _all_day_input(all_day_items((left, "x")), box=box), missed_enabled=False, timed_mode=NOTIFY
        )
        assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_SAME_DAY_IN_LIST)]


@pytest.mark.parametrize("left", ["2h", "5min", "1d2h"])
def test_validate_all_day_refuses_hours_and_minutes(left: str) -> None:
    """Hours and minutes are an invalid line in the all-day list."""
    errors = validate_all_day(_all_day_input(all_day_items((left, "x"))), missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | x"})]


# --- validate_texts --------------------------------------------------------------------------------------------------


def test_validate_texts_ok() -> None:
    """Valid texts, and the missed text with ``{missed_by}``, give no error."""
    user_input = {
        CONF_TITLE_TEXT: "{calendar_name}",
        CONF_ONGOING_TEXT: "Started: {event_name}",
        CONF_PAST_TEXT: "Over: {event_name}",
        CONF_MISSED_TEXT: "Missed {event_name} ({missed_by})",
    }

    assert not validate_texts(user_input)


def test_validate_texts_absent_keys_are_not_checked() -> None:
    """Only the texts present are validated."""
    assert not validate_texts({})
    assert validate_texts({CONF_PAST_TEXT: ""}) == [FieldError(CONF_PAST_TEXT, ERROR_EMPTY_TEXT)]


@pytest.mark.parametrize("key", [CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT])
def test_validate_texts_missed_by_only_in_the_missed_text(key: str) -> None:
    """``{missed_by}`` is an unknown marker in every text but the missed one."""
    assert validate_texts({key: "{missed_by}"}) == [FieldError(key, ERROR_UNKNOWN_MARKER, {"marker": "missed_by"})]
    assert not validate_texts({CONF_MISSED_TEXT: "{missed_by}"})


@pytest.mark.parametrize("key", [CONF_TITLE_TEXT, CONF_MISSED_TEXT])
@pytest.mark.parametrize(
    ("value", "code", "placeholders"),
    [
        ("", ERROR_EMPTY_TEXT, {}),
        ("   ", ERROR_EMPTY_TEXT, {}),
        (None, ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{event_name", ERROR_INVALID_TEMPLATE, {}),
    ],
)
def test_validate_texts_errors(key: str, value: Any, code: str, placeholders: dict[str, str]) -> None:
    """A global text must be non-empty, short enough and a valid template (title and missed: the two marker sets)."""
    assert validate_texts({key: value}) == [FieldError(key, code, placeholders)]


def test_validate_texts_reports_every_text() -> None:
    """One error per wrong text, in a fixed order."""
    errors = validate_texts({CONF_MISSED_TEXT: "{nope}", CONF_TITLE_TEXT: "", CONF_PAST_TEXT: "ok"})

    assert [error.field for error in errors] == [CONF_TITLE_TEXT, CONF_MISSED_TEXT]


# --- validate_timed: both kinds ignored --------------------------------------------------------------------------------


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ignored_with_all_day_ignored_is_nothing_to_notify(missed_enabled: bool) -> None:
    """Timed events ignored while all-day events are ignored too: ``nothing_to_notify`` on the timed mode."""
    errors = validate_timed(_timed_input(None, IGNORE), missed_enabled, all_day_mode=IGNORE)

    assert errors == [FieldError(CONF_TIMED_MODE, ERROR_NOTHING_TO_NOTIFY)]


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ignored_with_all_day_notified_is_valid(missed_enabled: bool) -> None:
    """Timed events ignored while all-day events are notified: nothing to say, whatever the field holds."""
    assert not validate_timed(_timed_input("garbage", IGNORE, box=False), missed_enabled, all_day_mode=NOTIFY)


@pytest.mark.parametrize("all_day_mode", [NOTIFY, IGNORE])
def test_validate_timed_notified_does_not_depend_on_the_all_day_mode(all_day_mode: KindMode) -> None:
    """Notified timed events keep their own checks, whatever the mode of the all-day events."""
    assert not validate_timed(_timed_input(), missed_enabled=True, all_day_mode=all_day_mode)
    errors = validate_timed(_timed_input(box=False), missed_enabled=True, all_day_mode=all_day_mode)
    assert errors == [FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]


# --- the cross-page rules on stored options --------------------------------------------------------------------------

STORED_TIMED = [{"offset": -15, "text": "a"}, {"offset": 0, "text": "b"}]
STORED_ALL_DAY = [{"days": 1, "text": "a"}, {"days": 0, "text": "b"}]
NO_START_TIMED = [{"offset": -15, "text": "a"}]
NO_START_ALL_DAY = [{"days": 1, "text": "a"}]


def _stored(**overrides: Any) -> dict[str, Any]:
    """Return valid options in stored shape (both kinds notified, notices on), with some keys replaced."""
    options: dict[str, Any] = {
        "missed_enabled": True,
        "timed_mode": "notify",
        "all_day_mode": "notify",
        "reminders": STORED_TIMED,
        "all_day_reminders": STORED_ALL_DAY,
    }
    options.update(overrides)
    return options


@pytest.mark.parametrize(
    ("rules", "expected"),
    [
        ([{"offset": 0, "text": "x"}], True),
        ([{"offset": -15, "text": "x"}, {"offset": 0, "text": "y"}], True),
        ([{"offset": 0}], False),
        ([{"offset": 0, "text": 5}], False),
        ([{"offset": -15, "text": "x"}], False),
        ([], False),
        ([{"offset": False, "text": "x"}], False),
        ([{"offset": 0.0, "text": "x"}], False),
        ([{"offset": "0", "text": "x"}], False),
        ([{"offset": None}], False),
        ([{"days": 0, "text": "x"}], False),
        ([5, "0", None, ["offset", 0]], False),
        ([5, {"offset": 0, "text": "x"}], True),
        ({"offset": 0}, False),
        ("offset 0", False),
        (None, False),
    ],
    ids=[
        "single",
        "among_others",
        "no_text",
        "text_not_a_string",
        "no_zero",
        "empty",
        "bool_is_not_zero",
        "float_is_not_zero",
        "string_is_not_zero",
        "none",
        "other_key",
        "not_mappings",
        "mapping_after_junk",
        "mapping_not_list",
        "string",
        "none_value",
    ],
)
def test_has_start_entry(rules: Any, expected: bool) -> None:
    """Only a list holding a mapping with the integer 0 and a text has a start entry; anything malformed does not."""
    assert _has_start_entry(rules, "offset") is expected
    assert (start_rule_text(rules, "offset") is not None) is expected


def test_has_start_entry_reads_the_given_key() -> None:
    """The key is a parameter: ``days`` for the all-day rules."""
    assert _has_start_entry([{"days": 0, "text": "x"}], "days") is True
    assert _has_start_entry([{"days": 1, "text": "x"}], "days") is False


@pytest.mark.parametrize(
    "options",
    [
        _stored(),
        _stored(missed_enabled=False, reminders=NO_START_TIMED, all_day_reminders=NO_START_ALL_DAY),
        _stored(timed_mode="ignore", reminders=NO_START_TIMED),
        _stored(all_day_mode="ignore", all_day_reminders=NO_START_ALL_DAY),
        _stored(timed_mode="ignore", reminders="garbage"),
    ],
    ids=["valid", "missed_off", "timed_ignored", "all_day_ignored", "ignored_garbage"],
)
def test_validate_missed_enabled_ok(options: dict[str, Any]) -> None:
    """Notices off, or a start entry on every notified kind: no error (an ignored kind needs none)."""
    assert not validate_missed_enabled(options)


@pytest.mark.parametrize(
    "options",
    [
        _stored(reminders=NO_START_TIMED),
        _stored(all_day_reminders=NO_START_ALL_DAY),
        _stored(reminders=NO_START_TIMED, all_day_reminders=NO_START_ALL_DAY),
        _stored(reminders=[{"offset": False, "text": "x"}]),
        _stored(reminders=[{"offset": 0.0, "text": "x"}]),
        _stored(all_day_reminders=[{"days": False, "text": "x"}]),
        _stored(reminders=[5]),
        _stored(all_day_reminders="garbage"),
        _stored(reminders=None),
        _stored(timed_mode="ignore", reminders="garbage", all_day_reminders=NO_START_ALL_DAY),
        {"missed_enabled": True, "reminders": NO_START_TIMED},
    ],
    ids=[
        "timed_missing",
        "all_day_missing",
        "both_missing",
        "bool_offset",
        "float_offset",
        "bool_days",
        "not_a_mapping",
        "not_a_list",
        "none",
        "other_kind_ignored",
        "defaulted_modes",
    ],
)
def test_validate_missed_enabled_requires_a_start_entry_on_each_notified_kind(options: dict[str, Any]) -> None:
    """One error on ``missed_enabled``, without placeholder, however many entries are missing."""
    assert validate_missed_enabled(options) == [FieldError(CONF_MISSED_ENABLED, ERROR_MISSED_REQUIRES_ZERO)]


def test_validate_missed_enabled_notices_default_to_on() -> None:
    """The switch missing from the options counts as on (the default), the rules missing as absent."""
    assert validate_missed_enabled({}) == [FieldError(CONF_MISSED_ENABLED, ERROR_MISSED_REQUIRES_ZERO)]


@pytest.mark.parametrize(
    "options",
    [
        _stored(),
        _stored(missed_enabled=False, reminders=NO_START_TIMED, all_day_reminders=NO_START_ALL_DAY),
        _stored(timed_mode="ignore", reminders=NO_START_TIMED),
        _stored(all_day_mode="ignore", all_day_reminders=NO_START_ALL_DAY),
    ],
    ids=["valid", "missed_off", "timed_ignored", "all_day_ignored"],
)
def test_validate_combination_ok(options: dict[str, Any]) -> None:
    """A valid combination gives no error."""
    assert not validate_combination(options)


def test_validate_combination_defaults_are_valid_only_with_their_rules() -> None:
    """Nothing stored: both kinds notified and notices on, so both start entries are missing."""
    assert validate_combination({}) == [
        FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START),
        FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0),
    ]


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_combination_both_ignored(missed_enabled: bool) -> None:
    """Both kinds ignored: ``nothing_to_notify`` on the all-day mode, and no missed error (nothing is notified)."""
    options = _stored(missed_enabled=missed_enabled, timed_mode="ignore", all_day_mode="ignore", reminders=[])

    assert validate_combination(options) == [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"reminders": NO_START_TIMED}, [FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]),
        ({"all_day_reminders": NO_START_ALL_DAY}, [FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)]),
        (
            {"reminders": NO_START_TIMED, "all_day_reminders": NO_START_ALL_DAY},
            [
                FieldError(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START),
                FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0),
            ],
        ),
        ({"reminders": NO_START_TIMED, "missed_enabled": False}, []),
    ],
    ids=["timed", "all_day", "both", "missed_off"],
)
def test_validate_combination_missing_start_entries(overrides: dict[str, Any], expected: list[FieldError]) -> None:
    """A missing start entry is reported on its own field, the timed one first, none when notices are off."""
    assert validate_combination(_stored(**overrides)) == expected


def test_validate_combination_an_ignored_kind_reports_only_the_other() -> None:
    """With one kind ignored the missed rule is held for the notified kind alone (the three errors never come together)."""
    options = _stored(reminders=NO_START_TIMED, all_day_reminders=NO_START_ALL_DAY, timed_mode="ignore")

    assert validate_combination(options) == [FieldError(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)]


# --- the start reminder box outside the list (revision 14) -------------------------------------------------------------


def _timed_page(items: Any = None, *, box: Any = True, text: Any = "start") -> dict[str, Any]:
    """Return a timed events page: the list, the start reminder box and its text."""
    return {CONF_REMINDERS: items, FORM_START_REMINDER: box, FORM_START_TEXT: text}


def _all_day_page(items: Any = None, *, box: Any = True, text: Any = "today") -> dict[str, Any]:
    """Return an all-day events page: the list, the same-day reminder box and its text."""
    return {CONF_ALL_DAY_REMINDERS: items, FORM_SAME_DAY_REMINDER: box, FORM_SAME_DAY_TEXT: text}


@pytest.mark.parametrize("left", ["0", "-0", "+0", "0min", "0h", "0h0", "0d", "0j", "0 h 0", "-0min", " 0 "])
def test_a_zero_in_the_timed_list_is_start_in_list(left: str) -> None:
    """Every spelling of 0 in the timed list is refused with ``start_in_list`` (no placeholder), on the list."""
    errors = _errors_of(timed_items((left, "x")), _timed_list)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_START_IN_LIST)]
    assert errors[0].placeholders == {}


@pytest.mark.parametrize("left", ["0", "0d", "0j", "-0", "+0", "0 D", " 0 "])
def test_a_zero_in_the_all_day_list_is_same_day_in_list_never_invalid_days(left: str) -> None:
    """Every spelling of 0 in the all-day list is ``same_day_in_list``: the bounds check never sees it."""
    errors = _errors_of(all_day_items((left, "x")), _all_day_list)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_SAME_DAY_IN_LIST)]
    assert errors[0].code != ERROR_INVALID_DAYS


@pytest.mark.parametrize(
    ("parser", "field", "key", "code"),
    [
        (_timed_list, CONF_REMINDERS, "offset", ERROR_START_IN_LIST),
        (_all_day_list, CONF_ALL_DAY_REMINDERS, "days", ERROR_SAME_DAY_IN_LIST),
    ],
    ids=["timed", "all_day"],
)
def test_a_zero_item_is_refused_without_checking_its_text_or_counting_as_seen(
    parser: Any, field: str, key: str, code: str
) -> None:
    """A 0 item with an invalid text still gives the in-list error only; two 0 items give two; none is a duplicate."""
    assert _errors_of([{key: "0", "text": "{nope}"}], parser) == [FieldError(field, code)]
    assert _errors_of([{key: "0", "text": ""}], parser) == [FieldError(field, code)]
    assert _errors_of([{key: "0", "text": "a"}, {key: "0d", "text": "b"}], parser) == [
        FieldError(field, code),
        FieldError(field, code),
    ]
    errors = _errors_of([{key: "0", "text": "a"}, {key: "1", "text": "b"}, {key: "0", "text": "c"}], parser)
    assert [error.code for error in errors] == [code, code]


def test_a_zero_item_does_not_hide_the_other_errors_nor_the_valid_items() -> None:
    """The other items of the list are still checked beside a 0 item, in item order."""
    items = timed_items(("0", "a"), ("garbage", "b"), ("5", "c"), ("5", "d"))

    errors = _errors_of(items, _timed_list)

    assert [error.code for error in errors] == [ERROR_START_IN_LIST, ERROR_INVALID_LINE, ERROR_DUPLICATE_OFFSET]


def test_a_ticked_start_box_adds_the_zero_rule_between_the_other_offsets() -> None:
    """The box gives the rule at offset 0 with the stripped text, sorted between the negative and positive offsets."""
    page = _timed_page(timed_items(("30", "after"), ("-15", "before")), text="  Now {event_name}\n ")

    assert parse_timed_page(page) == [
        ReminderRule(-15, "before"),
        ReminderRule(0, "Now {event_name}"),
        ReminderRule(30, "after"),
    ]


def test_a_ticked_same_day_box_adds_the_zero_rule_last() -> None:
    """The box gives the rule at 0 days with the stripped text, after the days before."""
    page = _all_day_page(all_day_items(("1", "tomorrow"), ("3", "in three")), text="  today \n")

    assert parse_all_day_page(page) == [AllDayRule(3, "in three"), AllDayRule(1, "tomorrow"), AllDayRule(0, "today")]


@pytest.mark.parametrize(
    "items", [None, [], "garbage", [{"offset": "", "text": ""}]], ids=["none", "empty", "str", "blank"]
)
def test_a_ticked_box_alone_is_one_rule_and_no_no_reminders(items: Any) -> None:
    """A ticked box with an empty list is a page with one reminder."""
    assert parse_timed_page(_timed_page(items)) == [ReminderRule(0, "start")]
    assert parse_all_day_page(_all_day_page(items)) == [AllDayRule(0, "today")]


@pytest.mark.parametrize("box", [None, False], ids=["none", "false"])
def test_an_unticked_box_leaves_the_list_alone(box: Any) -> None:
    """An unticked box adds nothing and its text, blank or not, is ignored."""
    for text in ("", "{nope}", "x" * (TEXT_MAX_LEN + 1), None, "fine"):
        assert parse_timed_page(_timed_page(timed_items(("-5", "a")), box=box, text=text)) == [ReminderRule(-5, "a")]
        assert parse_all_day_page(_all_day_page(all_day_items(("2", "a")), box=box, text=text)) == [AllDayRule(2, "a")]


def test_an_absent_box_is_unticked_and_an_absent_text_is_empty() -> None:
    """A page without the box key is unticked; a ticked box without a text is an empty text."""
    assert parse_timed_page({CONF_REMINDERS: timed_items(("-5", "a")), FORM_START_TEXT: "x"}) == [ReminderRule(-5, "a")]
    assert _errors_of_page(parse_timed_page, {FORM_START_REMINDER: True}) == [
        FieldError(FORM_START_TEXT, ERROR_EMPTY_TEXT)
    ]
    assert _errors_of_page(parse_all_day_page, {FORM_SAME_DAY_REMINDER: True}) == [
        FieldError(FORM_SAME_DAY_TEXT, ERROR_EMPTY_TEXT)
    ]


def _errors_of_page(parser: Any, page: dict[str, Any]) -> list[FieldError]:
    """Return the errors a page parser raises."""
    return _errors_of(page, parser)


@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        ("   ", ERROR_EMPTY_TEXT, {}),
        ("", ERROR_EMPTY_TEXT, {}),
        (None, ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": "1000"}),
        ("{missed_by}", ERROR_UNKNOWN_MARKER, {"marker": "missed_by"}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["blank", "empty", "none", "too_long", "missed_by", "unknown_marker", "invalid_template"],
)
def test_the_text_of_a_ticked_box_is_checked_on_the_text_field(
    text: Any, code: str, placeholders: dict[str, str]
) -> None:
    """A wrong start text is an error of the text field, and the page has no rule from the box."""
    timed = _errors_of_page(parse_timed_page, _timed_page(timed_items(("-5", "a")), text=text))
    all_day = _errors_of_page(parse_all_day_page, _all_day_page(all_day_items(("1", "a")), text=text))

    assert timed == [FieldError(FORM_START_TEXT, code, placeholders)]
    assert all_day == [FieldError(FORM_SAME_DAY_TEXT, code, placeholders)]


def test_a_start_text_at_the_length_limit_is_valid() -> None:
    """A start text of exactly ``TEXT_MAX_LEN`` characters is accepted."""
    text = "x" * TEXT_MAX_LEN

    assert parse_timed_page(_timed_page(text=text)) == [ReminderRule(0, text)]
    assert parse_all_day_page(_all_day_page(text=text)) == [AllDayRule(0, text)]


def test_the_box_text_error_comes_after_the_list_errors() -> None:
    """The errors of the list come first, then those of the text of the box."""
    errors = _errors_of_page(parse_timed_page, _timed_page(timed_items(("bad", "x")), text="{nope}"))

    assert [error.field for error in errors] == [CONF_REMINDERS, FORM_START_TEXT]


def test_no_reminders_needs_an_unticked_box_and_no_other_error() -> None:
    """``no_reminders`` is raised only for an unticked box, an empty list and no other error on the page."""
    assert _errors_of_page(parse_timed_page, _timed_page([], box=False)) == [
        FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)
    ]
    assert _errors_of_page(parse_all_day_page, _all_day_page([], box=False)) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)
    ]
    # An error elsewhere on the page (here a bad item, or a 0 item) replaces it.
    assert [e.code for e in _errors_of_page(parse_timed_page, _timed_page(timed_items(("0", "x")), box=False))] == [
        ERROR_START_IN_LIST
    ]
    # A ticked box with a bad text: only the text error, the page is not "empty".
    errors = _errors_of_page(parse_timed_page, _timed_page([], text="{nope}"))
    assert [error.code for error in errors] == [ERROR_UNKNOWN_MARKER]


def test_format_reminders_leaves_out_the_start_rule() -> None:
    """The list of the form shows no 0 rule: defaults give one item, a list of only the 0 rule gives none."""
    assert format_reminders([{"offset": -15, "text": "before"}, {"offset": 0, "text": "start"}]) == [
        {"offset": "-15min", "text": "before"}
    ]
    assert format_reminders([{"offset": 0, "text": "start"}]) == []
    assert format_all_day_reminders([{"days": 1, "text": "tomorrow"}, {"days": 0, "text": "today"}]) == [
        {"days": "1d", "text": "tomorrow"}
    ]
    assert format_all_day_reminders([{"days": 0, "text": "today"}]) == []


@pytest.mark.parametrize(
    ("rules", "item_key", "expected"),
    [
        ([{"offset": -15, "text": "a"}, {"offset": 0, "text": "start"}], "offset", "start"),
        ([{"days": 1, "text": "a"}, {"days": 0, "text": "today"}], "days", "today"),
        ([{"offset": 0, "text": ""}], "offset", ""),
        ([{"offset": 0, "text": "first"}, {"offset": 0, "text": "second"}], "offset", "first"),
        ([{"offset": -15, "text": "a"}], "offset", None),
        ([{"days": 1, "text": "a"}], "days", None),
        ([{"offset": 0, "text": "x"}], "days", None),
        ([{"offset": False, "text": "x"}], "offset", None),
        ([{"offset": 0.0, "text": "x"}], "offset", None),
        ([{"offset": "0", "text": "x"}], "offset", None),
        ([{"offset": 0, "text": 5}], "offset", None),
        ([{"offset": 0}], "offset", None),
        ([5, "x", None, ["offset", 0]], "offset", None),
        ({"offset": 0, "text": "x"}, "offset", None),
        ("offset", "offset", None),
        (None, "offset", None),
        ([], "offset", None),
    ],
    ids=[
        "timed",
        "all_day",
        "empty_text",
        "first_wins",
        "no_zero",
        "no_day_zero",
        "other_key",
        "bool",
        "float",
        "string",
        "text_not_str",
        "no_text",
        "not_mappings",
        "mapping_not_list",
        "string_rules",
        "none",
        "empty_list",
    ],
)
def test_start_rule_text(rules: Any, item_key: str, expected: str | None) -> None:
    """The text of the stored start rule; ``None`` for anything that is not a list holding the integer 0 and a text."""
    assert start_rule_text(rules, item_key) == expected


STORED_PAGES = [
    (
        [{"offset": -15, "text": "a"}, {"offset": 0, "text": "start"}],
        [{"days": 1, "text": "a"}, {"days": 0, "text": "day"}],
    ),
    ([{"offset": -15, "text": "a"}], [{"days": 2, "text": "a"}]),
    ([{"offset": 0, "text": "start"}], [{"days": 0, "text": "day"}]),
    (
        [{"offset": -10080, "text": "a"}, {"offset": 0, "text": "s"}, {"offset": 10080, "text": "b"}],
        [{"days": 7, "text": "a"}, {"days": 0, "text": "d"}],
    ),
]


@pytest.mark.parametrize(("timed", "all_day"), STORED_PAGES, ids=["defaults", "no_start", "only_start", "extremes"])
def test_the_page_round_trip_through_the_form(timed: list[dict[str, Any]], all_day: list[dict[str, Any]]) -> None:
    """Showing stored rules (list without 0, box from the 0 rule) and submitting them untouched gives the same rules."""
    start = start_rule_text(timed, "offset")
    page = {
        CONF_REMINDERS: format_reminders(timed),
        FORM_START_REMINDER: start is not None,
        FORM_START_TEXT: start or "default",
    }
    day = start_rule_text(all_day, "days")
    all_day_page = {
        CONF_ALL_DAY_REMINDERS: format_all_day_reminders(all_day),
        FORM_SAME_DAY_REMINDER: day is not None,
        FORM_SAME_DAY_TEXT: day or "default",
    }

    assert [{"offset": r.offset, "text": r.text} for r in parse_timed_page(page)] == timed
    assert [{"days": r.days, "text": r.text} for r in parse_all_day_page(all_day_page)] == all_day


def test_validate_combination_reports_the_missed_errors_on_the_boxes_in_order() -> None:
    """With nothing stored both start rules are missing: the timed error first, each on its box."""
    errors = validate_combination({})

    assert [(error.field, error.code) for error in errors] == [
        (FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START),
        (FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0),
    ]


# --- hide events and replace words (revision 17) ---------------------------------------------------------------------

CAP = FILTER_TEXT_MAX_LEN


def _codes(errors: list[FieldError]) -> list[tuple[str, str]]:
    """Return ``(field, code)`` of each error."""
    return [(error.field, error.code) for error in errors]


def test_hide_empty_input_is_valid_and_stored_empty() -> None:
    """Nothing submitted: no error, empty words and no pattern."""
    assert not validate_hide({})
    assert hide_options({}) == {"hidden_words": [], "hidden_pattern": ""}


def test_hide_words_are_cleaned_silently() -> None:
    """Blank words and duplicates are dropped without an error, the rest stays as typed (stripped), in order."""
    values = {"hidden_words": ["Poubelle", "", "  ", "poubelle ", "anniversaire", 4]}

    assert not validate_hide(values)
    assert hide_options(values)["hidden_words"] == ["Poubelle", "anniversaire"]


@pytest.mark.parametrize(("length", "valid"), [(CAP, True), (CAP + 1, False)])
def test_hide_word_length_cap(length: int, valid: bool) -> None:
    """A word of 200 characters is accepted, one of 201 gives ``text_too_long`` with ``{max}``."""
    errors = validate_hide({"hidden_words": ["a" * length]})

    assert (not errors) is valid
    if not valid:
        assert errors == [FieldError("hidden_words", ERROR_TEXT_TOO_LONG, {"max": "200"})]


def test_hide_a_long_word_is_measured_after_stripping() -> None:
    """The blanks around a word do not count."""
    assert not validate_hide({"hidden_words": [f"  {'a' * CAP}  "]})


@pytest.mark.parametrize("pattern", ["", "   ", None, 5])
def test_hide_a_blank_pattern_is_no_pattern(pattern: object) -> None:
    """A blank or non-string pattern is valid and stored as an empty string."""
    values = {"hidden_pattern": pattern}

    assert not validate_hide(values)
    assert hide_options(values)["hidden_pattern"] == ""


def test_hide_a_valid_pattern_is_stored_as_typed() -> None:
    """The pattern keeps its leading and trailing spaces."""
    pattern = " ^(sortir|rentrer) les poubelles$ "

    assert not validate_hide({"hidden_pattern": pattern})
    assert hide_options({"hidden_pattern": pattern})["hidden_pattern"] == pattern


def test_hide_an_invalid_pattern_gives_the_error_message() -> None:
    """A pattern that does not compile gives ``invalid_pattern`` with Python's message in ``{error}``."""
    errors = validate_hide({"hidden_pattern": "("})
    assert len(errors) == 1
    error = errors[0]

    assert (error.field, error.code) == ("hidden_pattern", ERROR_INVALID_PATTERN)
    assert error.placeholders["error"].strip()


def test_hide_a_pattern_is_checked_for_its_length_before_it_is_compiled() -> None:
    """201 characters give ``text_too_long`` even when the pattern would not compile."""
    assert validate_hide({"hidden_pattern": "(" * (CAP + 1)}) == [
        FieldError("hidden_pattern", ERROR_TEXT_TOO_LONG, {"max": "200"})
    ]
    assert not validate_hide({"hidden_pattern": "a" * CAP})


@pytest.mark.parametrize("pattern", ["x|", ".*", "a?", "^$"])
def test_hide_a_pattern_that_matches_nothing_is_refused(pattern: str) -> None:
    """A pattern that also matches an empty text would hide everything."""
    assert validate_hide({"hidden_pattern": pattern}) == [FieldError("hidden_pattern", ERROR_PATTERN_MATCHES_EMPTY)]


def test_hide_reports_one_error_per_field() -> None:
    """Both fields wrong: one error on each, words first."""
    errors = validate_hide({"hidden_words": ["a" * (CAP + 1)], "hidden_pattern": "("})

    assert _codes(errors) == [("hidden_words", ERROR_TEXT_TOO_LONG), ("hidden_pattern", ERROR_INVALID_PATTERN)]


@pytest.mark.parametrize("values", [{}, {"replacements": []}, {"replacements": None}, {"replacements": "x"}])
def test_replacements_empty_absent_or_not_a_list_are_valid(values: dict[str, Any]) -> None:
    """Nothing to replace is valid and stored as an empty list."""
    assert not validate_replacements(values)
    assert replacement_options(values) == {"replacements": []}


def test_replacements_are_stored_as_typed_in_order() -> None:
    """Spaces are kept, the order is kept, a missing replacement is empty, duplicates are accepted."""
    values = {
        "replacements": [
            {"search": " - anniversaire", "replace": ""},
            {"search": "a"},
            {"search": "a", "replace": "b"},
            "not a mapping",
            {"search": "", "replace": ""},
            {},
        ]
    }

    assert not validate_replacements(values)
    assert replacement_options(values) == {
        "replacements": [
            {"search": " - anniversaire", "replace": ""},
            {"search": "a", "replace": ""},
            {"search": "a", "replace": "b"},
        ]
    }


@pytest.mark.parametrize("search", ["", "  ", None])
def test_replacement_without_a_text_to_replace_is_refused(search: object) -> None:
    """A row with a replacement but no text to replace gives ``empty_search``."""
    assert validate_replacements({"replacements": [{"search": search, "replace": "x"}]}) == [
        FieldError("replacements", ERROR_EMPTY_SEARCH)
    ]


@pytest.mark.parametrize(
    "item",
    [{"search": "a" * (CAP + 1), "replace": ""}, {"search": "a", "replace": "b" * (CAP + 1)}],
    ids=["search", "replace"],
)
def test_replacement_texts_have_a_length_cap(item: dict[str, str]) -> None:
    """201 characters in either text give ``text_too_long`` with ``{max}``."""
    assert validate_replacements({"replacements": [item]}) == [
        FieldError("replacements", ERROR_TEXT_TOO_LONG, {"max": "200"})
    ]


def test_replacement_texts_of_200_characters_are_accepted() -> None:
    """The cap is inclusive."""
    assert not validate_replacements({"replacements": [{"search": "a" * CAP, "replace": "b" * CAP}]})


def test_replacements_report_the_first_item_in_error_only() -> None:
    """One error on the field, for the first bad item."""
    values = {
        "replacements": [
            {"search": "ok", "replace": ""},
            {"search": "", "replace": "x"},
            {"search": "a" * (CAP + 1), "replace": ""},
        ]
    }

    assert validate_replacements(values) == [FieldError("replacements", ERROR_EMPTY_SEARCH)]
