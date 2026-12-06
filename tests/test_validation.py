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
    OFFSET_MAX,
    OFFSET_MIN,
    TEXT_MAX_LEN,
    KindMode,
)
from custom_components.calendar_nevermiss.models import AllDayRule, ReminderRule
from custom_components.calendar_nevermiss.validation import (
    ERROR_DUPLICATE_DAYS,
    ERROR_DUPLICATE_OFFSET,
    ERROR_EMPTY_TEXT,
    ERROR_FALLBACK_OVERLAP,
    ERROR_INVALID_DAYS,
    ERROR_INVALID_DURATION,
    ERROR_INVALID_EXPIRY,
    ERROR_INVALID_LINE,
    ERROR_INVALID_OFFSET,
    ERROR_INVALID_SERVICE,
    ERROR_INVALID_TEMPLATE,
    ERROR_MISSED_REQUIRES_DAY0,
    ERROR_MISSED_REQUIRES_START,
    ERROR_MISSED_REQUIRES_ZERO,
    ERROR_NO_RECIPIENTS,
    ERROR_NO_REMINDERS,
    ERROR_NOTHING_TO_NOTIFY,
    ERROR_TEXT_TOO_LONG,
    ERROR_UNKNOWN_MARKER,
    FieldError,
    OptionsInvalid,
    _has_start_entry,
    format_all_day_reminders,
    format_days,
    format_duration_minutes,
    format_reminders,
    normalize_service_name,
    parse_all_day_reminders,
    parse_days,
    parse_duration_minutes,
    parse_expiry_minutes,
    parse_reminders,
    validate_all_day,
    validate_combination,
    validate_general,
    validate_missed_enabled,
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


# --- timed reminders -------------------------------------------------------------------------------------------------


def test_parse_reminders_sorts_by_offset() -> None:
    """Rules come back with offsets ascending, whatever the item order."""
    rules = parse_reminders(timed_items(("0", "Now {event_name}"), ("-15", "Soon"), ("30", "After")))

    assert rules == [ReminderRule(-15, "Soon"), ReminderRule(0, "Now {event_name}"), ReminderRule(30, "After")]


def test_parse_reminders_strips_the_text() -> None:
    """The text of a rule loses the whitespace around it, not the one inside."""
    assert parse_reminders(timed_items(("0", "  a  b \n"))) == [ReminderRule(0, "a  b")]


def test_parse_reminders_keeps_a_bar_and_newlines_in_the_text() -> None:
    """The text is a field of its own: a bar or a line break in it is text, not a separator."""
    rules = parse_reminders(timed_items(("0", "a | b"), ("-5", "first\nsecond")))

    assert rules == [ReminderRule(-5, "first\nsecond"), ReminderRule(0, "a | b")]


@pytest.mark.parametrize("left", ["no bar | 0", "0 | 0", "|", "abc", "1.5", "1d30", "0x10", "--5", "--"])
def test_parse_reminders_invalid_duration_is_an_invalid_line(left: str) -> None:
    """A duration that cannot be read is an invalid line, quoted as ``duration | text`` in the placeholder."""
    errors = _errors_of(timed_items((left, "text")), parse_reminders)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | text"})]


def test_parse_reminders_invalid_line_placeholder_is_stripped_and_on_one_line() -> None:
    """The placeholder shows the duration stripped and the text on one line, whitespace collapsed."""
    errors = _errors_of(timed_items(("  abc  ", "first \n  second\t\tthird")), parse_reminders)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": "abc | first second third"})]


def test_parse_reminders_invalid_line_placeholder_is_truncated() -> None:
    """A long invalid item is cut to 60 characters, ending with an ellipsis."""
    errors = _errors_of(timed_items(("x", "y" * 200)), parse_reminders)

    line = errors[0].placeholders["line"]
    assert len(line) == 60
    assert line.startswith("x | yyy")
    assert line.endswith("…")


def test_parse_reminders_invalid_line_placeholder_at_the_limit_is_not_cut() -> None:
    """An item of exactly 60 characters is shown whole."""
    shown = "x | " + "y" * 56

    errors = _errors_of(timed_items(("x", "y" * 56)), parse_reminders)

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
def test_parse_reminders_offset_bounds(minutes: int, ok: bool, shown: str) -> None:
    """Offsets run from 7 days before to 7 days after, both included, in minutes or in the notation the form shows.

    The error shows the value in the notation of the form.
    """
    for left in (str(minutes), shown):
        if ok:
            assert parse_reminders(timed_items((left, "x"))) == [ReminderRule(minutes, "x")]
        else:
            assert _errors_of(timed_items((left, "x")), parse_reminders) == [
                FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": shown})
            ]


def test_parse_reminders_duplicate_offset() -> None:
    """The same offset twice is a duplicate, even written differently."""
    errors = _errors_of(timed_items(("0", "a"), ("+0", "b"), ("-5", "c")), parse_reminders)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "0"})]


def test_parse_reminders_out_of_bounds_is_not_a_duplicate() -> None:
    """A repeated out-of-bounds number is reported as out of bounds each time."""
    errors = _errors_of(timed_items(("99999", "a"), ("99999", "b")), parse_reminders)

    assert [error.code for error in errors] == [ERROR_INVALID_OFFSET, ERROR_INVALID_OFFSET]


@pytest.mark.parametrize(
    "items",
    [[], [{}], [{"offset": "", "text": ""}], [{"offset": "  ", "text": "\n"}, {"offset": None, "text": None}]],
    ids=["empty_list", "empty_item", "empty_strings", "blank_items"],
)
def test_parse_reminders_no_reminders(items: list[dict[str, Any]]) -> None:
    """A field with no item, or only blank items, is an error."""
    assert _errors_of(items, parse_reminders) == [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]


def test_parse_reminders_missed_by_is_unknown_in_a_rule() -> None:
    """Only the missed text may use ``{missed_by}``."""
    errors = _errors_of(timed_items(("0", "{missed_by}")), parse_reminders)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "missed_by"})]


def test_parse_reminders_collects_every_error() -> None:
    """All the errors are reported together, in item order; the valid items do not hide them."""
    items = timed_items(("garbage", "x"), ("-5", "ok"), ("0", "{nope}"), ("-5", "dup"), ("99999", "far"))

    errors = _errors_of(items, parse_reminders)

    assert [error.code for error in errors] == [
        ERROR_INVALID_LINE,
        ERROR_UNKNOWN_MARKER,
        ERROR_DUPLICATE_OFFSET,
        ERROR_INVALID_OFFSET,
    ]


def test_options_invalid_message() -> None:
    """The exception message lists the field and the code of every error."""
    with pytest.raises(OptionsInvalid, match="reminders: invalid_line, reminders: unknown_marker"):
        parse_reminders(timed_items(("garbage", "x"), ("0", "{nope}")))


def test_field_error_default_placeholders_are_not_shared() -> None:
    """Each error has its own placeholders dictionary."""
    first = FieldError("a", "b")
    second = FieldError("a", "b")
    first.placeholders["x"] = "1"

    assert not second.placeholders


# --- what an object selector may submit -------------------------------------------------------------------------------

PARSERS = [(parse_reminders, CONF_REMINDERS, "offset"), (parse_all_day_reminders, CONF_ALL_DAY_REMINDERS, "days")]
PARSER_IDS = ["timed", "all_day"]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
@pytest.mark.parametrize(
    "value",
    [None, "", "0 | text", 5, {"offset": "0", "days": "0", "text": "x"}, ("a",), {"a", "b"}],
    ids=["none", "empty_string", "string", "number", "single_mapping", "tuple", "set"],
)
def test_a_value_that_is_not_a_list_is_no_item(parser: Any, field: str, key: str, value: Any) -> None:
    """Anything but a list (absent, a string, one mapping...) reads as an empty field."""
    assert _errors_of(value, parser) == [FieldError(field, ERROR_NO_REMINDERS)]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
@pytest.mark.parametrize(
    "item",
    ["0 | text", 5, None, ["0", "text"], ("0", "text"), True],
    ids=["string", "number", "none", "list", "tuple", "bool"],
)
def test_an_item_that_is_not_a_mapping_is_skipped(parser: Any, field: str, key: str, item: Any) -> None:
    """An item that is not a mapping is left out: alone it leaves the field empty, beside a valid one it is ignored."""
    assert _errors_of([item], parser) == [FieldError(field, ERROR_NO_REMINDERS)]
    assert len(parser([item, {key: "0", "text": "x"}, item])) == 1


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
    assert _errors_of([{key: "0", "text": text}], parser) == [FieldError(field, code, placeholders)]


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_a_text_at_the_length_limit_is_valid(parser: Any, field: str, key: str) -> None:
    """A text of exactly ``TEXT_MAX_LEN`` characters is accepted."""
    assert parser([{key: "0", "text": "x" * TEXT_MAX_LEN}])[0].text == "x" * TEXT_MAX_LEN


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_an_item_with_neither_a_duration_nor_a_text_is_skipped(parser: Any, field: str, key: str) -> None:
    """A blank item (empty, whitespace, ``None``) is left out like a blank line, even between valid ones."""
    items = [
        {key: "1", "text": "a"},
        {},
        {key: "", "text": ""},
        {key: "  ", "text": " \n "},
        {key: None, "text": None},
        {key: "0", "text": "b"},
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
    assert len(parser([{key: "0", "text": "x", "other": "y"}])) == 1


@pytest.mark.parametrize(("parser", "field", "key"), PARSERS, ids=PARSER_IDS)
def test_the_other_kind_of_duration_key_is_not_read(parser: Any, field: str, key: str) -> None:
    """An item written for the other field (``days`` in the timed field, ``offset`` in the all-day one) has no duration."""
    other = "days" if key == "offset" else "offset"

    assert _errors_of([{other: "0", "text": "x"}], parser) == [FieldError(field, ERROR_INVALID_LINE, {"line": " | x"})]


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


def test_parse_reminders_mixed_notations_sorted_by_minutes() -> None:
    """Items in several notations are sorted on the value in minutes."""
    items = timed_items(("1d", "a"), ("0", "b"), ("-1d12h", "c"), ("2h", "d"), ("-15 min", "e"), ("4h35", "f"))

    rules = parse_reminders(items)

    assert [rule.offset for rule in rules] == [-2160, -15, 0, 120, 275, 1440]
    assert [rule.text for rule in rules] == ["c", "e", "b", "d", "f", "a"]


def test_parse_reminders_huge_number_is_unreadable_not_out_of_bounds() -> None:
    """A number of 19 digits is an invalid line (never an exception), unlike 18 digits, which is out of bounds."""
    assert _errors_of(timed_items(("9" * 19, "x")), parse_reminders) == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": f"{'9' * 19} | x"})
    ]
    errors = _errors_of(timed_items(("9" * 18, "x")), parse_reminders)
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
def test_parse_reminders_duplicates_across_notations(lefts: tuple[str, str], shown: str) -> None:
    """The same value in minutes written two ways is a duplicate, shown in the canonical notation."""
    items = timed_items((lefts[0], "a"), (lefts[1], "b"))

    assert _errors_of(items, parse_reminders) == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": shown})]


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


def test_parse_all_day_reminders_sorts_by_days_descending() -> None:
    """The farthest reminder comes first."""
    rules = parse_all_day_reminders(all_day_items(("0", "today"), ("2", "in two days"), ("1", "tomorrow")))

    assert rules == [AllDayRule(2, "in two days"), AllDayRule(1, "tomorrow"), AllDayRule(0, "today")]


@pytest.mark.parametrize(
    ("days", "ok", "other_notations"),
    [(-1, False, ()), (0, True, ()), (7, True, ("7j", "7 D")), (8, False, ("8j",)), (61, False, ())],
    ids=["minus_1d", "0d", "7d", "8d", "61d"],
)
def test_parse_all_day_reminders_bounds(days: int, ok: bool, other_notations: tuple[str, ...]) -> None:
    """Days run from 0 to 7, both included, written as a number, ``<n>d`` or ``<n>j``.

    The error shows the value in the canonical notation.
    """
    for left in (str(days), f"{days}d", *other_notations):
        if ok:
            assert parse_all_day_reminders(all_day_items((left, "x"))) == [AllDayRule(days, "x")]
        else:
            assert _errors_of(all_day_items((left, "x")), parse_all_day_reminders) == [
                FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": f"{days}d"})
            ]


def test_parse_all_day_reminders_other_errors() -> None:
    """Duplicates, an empty field and a bad item carry the code of the all-day field."""
    assert _errors_of(all_day_items(("1", "a"), ("1", "b")), parse_all_day_reminders) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_DUPLICATE_DAYS, {"value": "1d"})
    ]
    assert _errors_of([], parse_all_day_reminders) == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]
    assert _errors_of(all_day_items(("tomorrow", "x")), parse_all_day_reminders) == [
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
        ("0d", 0),
        ("0j", 0),
        ("007d", 7),
        ("  3  d  ", 3),
    ],
)
def test_parse_all_day_reminders_accepted_forms(left: str, days: int) -> None:
    """A day count is a bare number or ``<n>d`` (``j`` too), with any spaces and case, and an optional ``+``."""
    assert parse_all_day_reminders(all_day_items((left, "x"))) == [AllDayRule(days, "x")]


@pytest.mark.parametrize(
    "left", ["2h", "5min", "1d2h", "1d2h30", "4h35", "2h5", "d", "j", "-", "1.5d", "2days", "2 jours"]
)
def test_parse_all_day_reminders_refuses_hours_and_minutes(left: str) -> None:
    """Hours, minutes and anything else than days make an unreadable item, quoted in the placeholder."""
    assert _errors_of(all_day_items((left, "x")), parse_all_day_reminders) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | x"})
    ]


@pytest.mark.parametrize("lefts", [("1", "1d"), ("1d", "1j"), ("1j", "+1"), ("0", "0d")])
def test_parse_all_day_reminders_duplicates_across_notations(lefts: tuple[str, str]) -> None:
    """The same number of days in two notations is a duplicate."""
    errors = _errors_of(all_day_items((lefts[0], "a"), (lefts[1], "b")), parse_all_day_reminders)

    assert [error.code for error in errors] == [ERROR_DUPLICATE_DAYS]


# --- formatting and round trip ---------------------------------------------------------------------------------------


def test_format_reminders_canonical_order() -> None:
    """Stored rules become items ascending by offset, with the compact duration; malformed ones are skipped."""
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
        {"offset": "0", "text": "Now"},
        {"offset": "4h05", "text": "Later"},
    ]


def test_format_all_day_reminders_canonical_order() -> None:
    """Stored all-day rules become items with the largest number of days first; malformed ones are skipped."""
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
        {"days": "0", "text": "Today"},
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
        stored = [{"offset": minutes, "text": "t"}]
        rules = parse_reminders(format_reminders(stored))
        assert [{"offset": rule.offset, "text": rule.text} for rule in rules] == stored, minutes


def test_all_day_reminders_round_trip_on_the_whole_range() -> None:
    """One all-day item written by the form is read back to the same stored rule, for every accepted day count."""
    for days in range(DAYS_MIN, DAYS_MAX + 1):
        stored = [{"days": days, "text": "t"}]
        rules = parse_all_day_reminders(format_all_day_reminders(stored))
        assert [{"days": rule.days, "text": rule.text} for rule in rules] == stored, days


# --- service names ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("mobile_app_pixel", "mobile_app_pixel"),
        ("  Mobile_App_Pixel  ", "mobile_app_pixel"),
        ("notify.mobile_app_pixel", "mobile_app_pixel"),
        (" Notify.Mobile_App_Pixel ", "mobile_app_pixel"),
        ("NOTIFY.alice", "alice"),
        ("my_notify.alice", "my_notify.alice"),
        ("", ""),
        ("notify.", ""),
    ],
)
def test_normalize_service_name(value: str, expected: str) -> None:
    """A service name is stripped, lower-cased and loses a leading ``notify.``."""
    assert normalize_service_name(value) == expected


# --- validate_general ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "user_input",
    [
        {
            CONF_RECIPIENTS: ["alice", "notify.bob"],
            CONF_FALLBACK_RECIPIENTS: ["carol"],
            CONF_EXPIRY_MINUTES: "30min",
            CONF_MISSED_EXPIRY_MINUTES: "1d",
        },
        {CONF_RECIPIENTS: ["Mobile_App_2", "notify.a1"], CONF_FALLBACK_RECIPIENTS: ["_x_"]},
        {CONF_RECIPIENTS: ["alice", " ", "notify."], CONF_FALLBACK_RECIPIENTS: ["", "carol"]},
    ],
    ids=["recipients_and_expiries", "valid_slugs_any_case", "blank_names_are_dropped"],
)
def test_validate_general_ok(user_input: dict[str, Any]) -> None:
    """Valid recipients and expiries give no error.

    Letters, digits and underscores are valid slugs, in any case, with or without ``notify.``. Blank names are dropped
    before the check, so they are not reported as invalid services.
    """
    assert not validate_general(user_input)


@pytest.mark.parametrize(
    "user_input",
    [
        {},
        {CONF_RECIPIENTS: []},
        {CONF_RECIPIENTS: "alice"},
        {CONF_RECIPIENTS: None},
        {CONF_RECIPIENTS: [""]},
        {CONF_RECIPIENTS: ["   "]},
        {CONF_RECIPIENTS: ["notify."]},
        {CONF_RECIPIENTS: ["  ", "notify."]},
        {CONF_RECIPIENTS: [" ", "notify."], CONF_FALLBACK_RECIPIENTS: ["carol"]},
        {CONF_FALLBACK_RECIPIENTS: ["carol"]},
    ],
    ids=[
        "absent",
        "empty_list",
        "not_a_list",
        "none",
        "empty_name",
        "blank_name",
        "prefix_only",
        "blank_names",
        "blank_names_with_a_fallback",
        "fallback_only",
    ],
)
def test_validate_general_no_recipients(user_input: dict[str, Any]) -> None:
    """Without a list of recipients, or with names that clean up to nothing, there is one ``no_recipients`` error.

    A valid fallback does not change it (no overlap is possible), and the expiry fields are optional.
    """
    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


def test_validate_general_fallback_overlap() -> None:
    """A fallback recipient that is also a recipient is an error, once per service, after normalisation."""
    user_input = {
        CONF_RECIPIENTS: ["alice", "bob"],
        CONF_FALLBACK_RECIPIENTS: ["Notify.Alice", "alice", "carol", "bob"],
    }

    assert validate_general(user_input) == [
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "alice"}),
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "bob"}),
    ]


@pytest.mark.parametrize("key", [CONF_RECIPIENTS, CONF_FALLBACK_RECIPIENTS])
@pytest.mark.parametrize(
    ("name", "shown"),
    [("bad name", "bad name"), ("a.b", "a.b"), ("é", "é"), ("Notify.Bad-Name", "bad-name"), ("a/b", "a/b")],
)
def test_validate_general_invalid_service(key: str, name: str, shown: str) -> None:
    """A name that is not a service slug is reported on its own field, in its normalised form."""
    user_input = {CONF_RECIPIENTS: ["alice"], key: ["alice" if key == CONF_RECIPIENTS else "carol", name]}

    assert validate_general(user_input) == [FieldError(key, ERROR_INVALID_SERVICE, {"service": shown})]


def test_validate_general_reports_each_invalid_service() -> None:
    """Every invalid name has its own error, recipients first."""
    user_input = {CONF_RECIPIENTS: ["ok", "a b", "c.d"], CONF_FALLBACK_RECIPIENTS: ["é"]}

    assert validate_general(user_input) == [
        FieldError(CONF_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "a b"}),
        FieldError(CONF_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "c.d"}),
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "é"}),
    ]


def test_validate_general_overlap_is_computed_on_cleaned_lists() -> None:
    """``Notify.A`` as a recipient and ``a`` as a fallback overlap, reported once even when repeated."""
    user_input = {CONF_RECIPIENTS: ["Notify.A", "notify.a"], CONF_FALLBACK_RECIPIENTS: ["a", "A", "notify.a"]}

    assert validate_general(user_input) == [
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "a"}),
    ]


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

TIMED = timed_items(("-15", "before"), ("0", "start"))
ALL_DAY = all_day_items(("1", "tomorrow"), ("0", "today"))
NOTIFY = KindMode.NOTIFY
IGNORE = KindMode.IGNORE


def _timed_input(reminders: Any = TIMED, mode: Any = NOTIFY) -> dict[str, Any]:
    """Return the submitted values of the timed events form."""
    return {CONF_TIMED_MODE: mode, CONF_REMINDERS: reminders}


def _all_day_input(all_day: Any = ALL_DAY, mode: Any = NOTIFY) -> dict[str, Any]:
    """Return the submitted values of the all-day events form."""
    return {CONF_ALL_DAY_MODE: mode, CONF_ALL_DAY_REMINDERS: all_day}


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ok(missed_enabled: bool) -> None:
    """Rules with a start step are valid whether notices are enabled or not."""
    assert not validate_timed(_timed_input(), missed_enabled, all_day_mode=NOTIFY)


def test_validate_timed_missed_requires_the_start_step() -> None:
    """With notices enabled, a timed rule at offset 0 is required."""
    errors = validate_timed(
        _timed_input(timed_items(("-15", "before"), ("30", "after"))), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


def test_validate_timed_missed_disabled_needs_no_start_step() -> None:
    """Without notices, no entry is required at 0."""
    assert not validate_timed(_timed_input(timed_items(("-15", "x"))), missed_enabled=False, all_day_mode=NOTIFY)


def test_validate_timed_ignored_without_the_field() -> None:
    """The reminders field may be absent altogether when timed events are ignored."""
    assert not validate_timed({CONF_TIMED_MODE: "ignore"}, missed_enabled=True, all_day_mode=NOTIFY)


@pytest.mark.parametrize(
    "reminders", [[], None, "", [{"offset": "", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_timed_empty_field_when_notified(reminders: Any) -> None:
    """An empty or absent timed field is a single ``no_reminders`` error (no missed error on top)."""
    expected = [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]

    assert validate_timed(_timed_input(reminders), missed_enabled=True, all_day_mode=NOTIFY) == expected
    assert validate_timed({CONF_TIMED_MODE: "notify"}, missed_enabled=True, all_day_mode=NOTIFY) == expected


def test_validate_timed_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the field is checked."""
    assert validate_timed({CONF_REMINDERS: []}, missed_enabled=True, all_day_mode=NOTIFY) == [
        FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)
    ]


def test_validate_timed_item_errors_come_with_the_missed_rule() -> None:
    """Item errors are returned alongside the missed rule of the valid items."""
    errors = validate_timed(
        _timed_input(timed_items(("bad", "x"), ("-5", "x"))), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert [(error.field, error.code) for error in errors] == [
        (CONF_REMINDERS, ERROR_INVALID_LINE),
        (CONF_REMINDERS, ERROR_MISSED_REQUIRES_START),
    ]


@pytest.mark.parametrize("start", ["0", "0min", "0h", "0d", "+0", "-0", "0j", "0h0", "0 min"])
def test_validate_timed_missed_start_in_any_notation(start: str) -> None:
    """The start step is the offset 0, however it is written."""
    assert not validate_timed(
        _timed_input(timed_items(("-15min", "before"), (start, "start"))), missed_enabled=True, all_day_mode=NOTIFY
    )


@pytest.mark.parametrize("left", ["15min", "1h", "-1d"])
def test_validate_timed_missed_requires_start_with_durations(left: str) -> None:
    """A duration that is not zero does not satisfy the start requirement."""
    errors = validate_timed(_timed_input(timed_items((left, "x"))), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


def test_validate_timed_a_start_item_without_a_text_does_not_satisfy_the_rule() -> None:
    """An item at 0 whose text is empty is an error of its own and is not a start step: the missed rule applies too."""
    errors = validate_timed(
        _timed_input(timed_items(("-15", "x"), ("0", ""))), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert [error.code for error in errors] == [ERROR_EMPTY_TEXT, ERROR_MISSED_REQUIRES_START]


def test_validate_timed_duration_errors_use_the_readable_value() -> None:
    """Out-of-bounds and duplicate offsets are shown in the notation of the form."""
    errors = validate_timed(
        _timed_input(timed_items(("8d", "a"), ("0", "b"), ("0h", "c"))), missed_enabled=True, all_day_mode=NOTIFY
    )

    assert errors == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": "8d"}),
        FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "0"}),
    ]


def test_validate_timed_text_errors_are_on_the_reminders_field() -> None:
    """A wrong text is reported on the reminders field, with the placeholders of the error."""
    errors = validate_timed(_timed_input(timed_items(("0", "{nope}"))), missed_enabled=True, all_day_mode=NOTIFY)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "nope"})]


@pytest.mark.parametrize("kind", ["timed", "all_day"])
@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
@pytest.mark.parametrize(
    "reminders",
    [
        {"timed": timed_items(("garbage", "x")), "all_day": all_day_items(("garbage", "x"))},
        {"timed": [], "all_day": []},
        {"timed": None, "all_day": None},
        {"timed": "garbage", "all_day": "garbage"},
        {"timed": timed_items(("-15", "x")), "all_day": all_day_items(("1", "x"))},
        {"timed": timed_items(("bad", "x"), ("-5", "x")), "all_day": all_day_items(("99", "x"))},
        {"timed": [5], "all_day": [5]},
    ],
    ids=["garbage", "empty", "none", "string", "no_start_step", "invalid_items", "not_a_mapping"],
)
def test_validate_ignored_kind_skips_parsing_and_the_start_rule(
    kind: str, mode: Any, reminders: dict[str, Any]
) -> None:
    """When a kind of event is ignored (the other one notified), its field is neither parsed nor held to the start rule."""
    if kind == "timed":
        assert not validate_timed(_timed_input(reminders[kind], mode), missed_enabled=True, all_day_mode=NOTIFY)
    else:
        assert not validate_all_day(_all_day_input(reminders[kind], mode), missed_enabled=True, timed_mode=NOTIFY)


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_all_day_ok(timed_mode: KindMode, missed_enabled: bool) -> None:
    """Rules with a day-zero step are valid, whatever the mode of the timed events."""
    assert not validate_all_day(_all_day_input(), missed_enabled, timed_mode)


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
def test_validate_all_day_missed_requires_day_zero(timed_mode: KindMode) -> None:
    """With notices enabled and all-day events notified, a rule at 0 days is required."""
    items = all_day_items(("2", "in two"), ("1", "tomorrow"))

    errors = validate_all_day(_all_day_input(items), missed_enabled=True, timed_mode=timed_mode)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)]


def test_validate_all_day_missed_disabled_needs_no_day_zero() -> None:
    """Without notices, no entry is required at 0 days."""
    assert not validate_all_day(_all_day_input(all_day_items(("1", "x"))), missed_enabled=False, timed_mode=NOTIFY)


@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
def test_validate_all_day_both_ignored_is_nothing_to_notify(mode: Any) -> None:
    """Ignoring both kinds is refused on the mode field of the all-day page, and only the mode is reported."""
    garbage = all_day_items(("garbage", "x"))

    errors = validate_all_day(_all_day_input(garbage, mode), missed_enabled=True, timed_mode=IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]


@pytest.mark.parametrize(
    "all_day", [[], None, "", [{"days": " ", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_all_day_empty_field_when_notified(all_day: Any) -> None:
    """An empty all-day field is a single ``no_reminders`` error when all-day events are notified."""
    expected = [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]

    assert validate_all_day(_all_day_input(all_day), missed_enabled=True, timed_mode=NOTIFY) == expected


def test_validate_all_day_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the all-day field is checked."""
    errors = validate_all_day({CONF_ALL_DAY_REMINDERS: []}, missed_enabled=False, timed_mode=IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_string_mode_is_notify() -> None:
    """The mode may be the plain string stored in the entry."""
    errors = validate_all_day(_all_day_input([], "notify"), missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_item_errors_come_with_the_missed_rule() -> None:
    """Item errors are returned, alongside the missed rule of the valid items."""
    errors = validate_all_day(
        _all_day_input(all_day_items(("99", "x"), ("2", "y"))), missed_enabled=True, timed_mode=NOTIFY
    )

    assert [(error.field, error.code) for error in errors] == [
        (CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS),
        (CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0),
    ]


@pytest.mark.parametrize("day_zero", ["0", "0d", "0j", "0 D", "+0"])
def test_validate_all_day_missed_day_zero_in_any_notation(day_zero: str) -> None:
    """The all-day start step is 0 days, however it is written."""
    items = all_day_items(("1d", "tomorrow"), (day_zero, "today"))

    assert not validate_all_day(_all_day_input(items), missed_enabled=True, timed_mode=NOTIFY)


@pytest.mark.parametrize("left", ["2h", "5min", "1d2h"])
def test_validate_all_day_refuses_hours_and_minutes(left: str) -> None:
    """Hours and minutes are an invalid line in the all-day field, and they do not count as the day-zero rule."""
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
    assert not validate_timed(_timed_input("garbage", IGNORE), missed_enabled, all_day_mode=NOTIFY)


@pytest.mark.parametrize("all_day_mode", [NOTIFY, IGNORE])
def test_validate_timed_notified_does_not_depend_on_the_all_day_mode(all_day_mode: KindMode) -> None:
    """Notified timed events keep their own checks, whatever the mode of the all-day events."""
    assert not validate_timed(_timed_input(), missed_enabled=True, all_day_mode=all_day_mode)
    errors = validate_timed(_timed_input(timed_items(("-15", "x"))), missed_enabled=True, all_day_mode=all_day_mode)
    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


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
        ([{"offset": 0}], True),
        ([{"offset": -15, "text": "x"}], False),
        ([], False),
        ([{"offset": False, "text": "x"}], False),
        ([{"offset": 0.0, "text": "x"}], False),
        ([{"offset": "0", "text": "x"}], False),
        ([{"offset": None}], False),
        ([{"days": 0, "text": "x"}], False),
        ([5, "0", None, ["offset", 0]], False),
        ([5, {"offset": 0}], True),
        ({"offset": 0}, False),
        ("offset 0", False),
        (None, False),
    ],
    ids=[
        "single",
        "among_others",
        "no_text",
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
    """Only a list holding a mapping whose key is the integer 0 has a start entry; anything malformed does not."""
    assert _has_start_entry(rules, "offset") is expected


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
        FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START),
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0),
    ]


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_combination_both_ignored(missed_enabled: bool) -> None:
    """Both kinds ignored: ``nothing_to_notify`` on the all-day mode, and no missed error (nothing is notified)."""
    options = _stored(missed_enabled=missed_enabled, timed_mode="ignore", all_day_mode="ignore", reminders=[])

    assert validate_combination(options) == [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"reminders": NO_START_TIMED}, [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]),
        ({"all_day_reminders": NO_START_ALL_DAY}, [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)]),
        (
            {"reminders": NO_START_TIMED, "all_day_reminders": NO_START_ALL_DAY},
            [
                FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START),
                FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0),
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

    assert validate_combination(options) == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)]
