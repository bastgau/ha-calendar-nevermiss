"""Tests of the parsing and validation of the options typed in the forms."""

from typing import Any

from custom_components.calendar_nevermiss.const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_EXPIRY_MINUTES,
    CONF_FALLBACK_RECIPIENTS,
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
    ERROR_NO_RECIPIENTS,
    ERROR_NO_REMINDERS,
    ERROR_NOTHING_TO_NOTIFY,
    ERROR_TEXT_TOO_LONG,
    ERROR_UNKNOWN_MARKER,
    FieldError,
    OptionsInvalid,
    format_all_day_lines,
    format_days,
    format_duration_minutes,
    format_reminder_lines,
    normalize_service_name,
    parse_all_day_lines,
    parse_days,
    parse_duration_minutes,
    parse_expiry_minutes,
    parse_reminder_lines,
    validate_all_day,
    validate_general,
    validate_texts,
    validate_timed,
)
import pytest


def _errors_of(text: str, parser: Any) -> list[FieldError]:
    """Return the errors a parser raises for a text."""
    with pytest.raises(OptionsInvalid) as raised:
        parser(text)
    return raised.value.errors


# --- timed reminder lines --------------------------------------------------------------------------------------------


def test_parse_reminder_lines_sorts_by_offset() -> None:
    """Rules come back with offsets ascending, whatever the line order."""
    rules = parse_reminder_lines("0 | Now {event_name}\n-15 | Soon\n30 | After")

    assert rules == [ReminderRule(-15, "Soon"), ReminderRule(0, "Now {event_name}"), ReminderRule(30, "After")]


@pytest.mark.parametrize(
    ("line", "offset"),
    [
        ("+15 | x", 15),
        ("-15 | x", -15),
        ("0 | x", 0),
        ("+0 | x", 0),
        ("-0 | x", 0),
        ("007 | x", 7),
        ("  -5   |   x  ", -5),
    ],
)
def test_parse_reminder_lines_number_forms(line: str, offset: int) -> None:
    """An offset may carry a sign, leading zeros and spaces."""
    assert parse_reminder_lines(line) == [ReminderRule(offset, "x")]


def test_parse_reminder_lines_ignores_blank_lines_and_splits_on_first_bar() -> None:
    """Blank lines are ignored; only the first ``|`` separates the offset from the text."""
    rules = parse_reminder_lines("\n   \n0 | a | b\n\r\n  -5|c  \n")

    assert rules == [ReminderRule(-5, "c"), ReminderRule(0, "a | b")]


@pytest.mark.parametrize(
    "line",
    ["no bar", "abc | text", "1.5 | text", " | text", "| text", "1d30 | text", "0x10 | text", "--5 | x", "-- | x"],
)
def test_parse_reminder_lines_invalid_line(line: str) -> None:
    """A line without a bar or with a non-integer offset is invalid, and quoted in the placeholder."""
    errors = _errors_of(line, parse_reminder_lines)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": line.strip()})]


def test_parse_reminder_lines_invalid_line_placeholder_is_truncated() -> None:
    """A long invalid line is cut in the placeholder."""
    errors = _errors_of("x" * 200, parse_reminder_lines)

    assert len(errors[0].placeholders["line"]) == 60
    assert errors[0].placeholders["line"].endswith("…")


@pytest.mark.parametrize(
    ("value", "ok", "shown"),
    [
        (-10081, False, "-7d1min"),
        (-10080, True, "-7d"),
        (10080, True, "7d"),
        (10081, False, "7d1min"),
        (99999, False, "69d10h39"),
    ],
)
def test_parse_reminder_lines_offset_bounds(value: int, ok: bool, shown: str) -> None:
    """Offsets run from 7 days before to 7 days after the start, both included; the error shows a readable value."""
    if ok:
        assert parse_reminder_lines(f"{value} | x")[0].offset == value
        assert parse_reminder_lines(f"{shown} | x")[0].offset == value
    else:
        assert _errors_of(f"{value} | x", parse_reminder_lines) == [
            FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": shown})
        ]


def test_parse_reminder_lines_duplicate_offset() -> None:
    """The same offset twice is a duplicate, even written differently."""
    errors = _errors_of("0 | a\n+0 | b\n-5 | c", parse_reminder_lines)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "0"})]


def test_parse_reminder_lines_out_of_bounds_is_not_a_duplicate() -> None:
    """A repeated out-of-bounds number is reported as out of bounds each time."""
    errors = _errors_of("99999 | a\n99999 | b", parse_reminder_lines)

    assert [error.code for error in errors] == [ERROR_INVALID_OFFSET, ERROR_INVALID_OFFSET]


@pytest.mark.parametrize("text", ["", "   ", "\n\n  \n"])
def test_parse_reminder_lines_no_reminders(text: str) -> None:
    """A field with no line at all is an error."""
    assert _errors_of(text, parse_reminder_lines) == [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]


def test_parse_reminder_lines_text_errors() -> None:
    """The text of a line must be non-empty, short enough and a valid template."""
    long_text = "x" * (TEXT_MAX_LEN + 1)

    assert _errors_of("0 |   ", parse_reminder_lines) == [FieldError(CONF_REMINDERS, ERROR_EMPTY_TEXT)]
    assert _errors_of("0 |", parse_reminder_lines) == [FieldError(CONF_REMINDERS, ERROR_EMPTY_TEXT)]
    assert _errors_of(f"0 | {long_text}", parse_reminder_lines) == [
        FieldError(CONF_REMINDERS, ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)})
    ]
    assert _errors_of("0 | {nope}", parse_reminder_lines) == [
        FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "nope"})
    ]
    assert _errors_of("0 | {event_name", parse_reminder_lines) == [FieldError(CONF_REMINDERS, ERROR_INVALID_TEMPLATE)]


def test_parse_reminder_lines_text_at_the_length_limit_is_valid() -> None:
    """A text of exactly ``TEXT_MAX_LEN`` characters is accepted."""
    assert parse_reminder_lines(f"0 | {'x' * TEXT_MAX_LEN}")[0].text == "x" * TEXT_MAX_LEN


def test_parse_reminder_lines_missed_by_is_unknown_in_a_rule() -> None:
    """Only the missed text may use ``{missed_by}``."""
    errors = _errors_of("0 | {missed_by}", parse_reminder_lines)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_UNKNOWN_MARKER, {"marker": "missed_by"})]


def test_parse_reminder_lines_collects_every_error() -> None:
    """All the errors are reported together, in line order; the valid lines do not hide them."""
    errors = _errors_of("garbage\n-5 | ok\n0 | {nope}\n-5 | dup\n99999 | far", parse_reminder_lines)

    assert [error.code for error in errors] == [
        ERROR_INVALID_LINE,
        ERROR_UNKNOWN_MARKER,
        ERROR_DUPLICATE_OFFSET,
        ERROR_INVALID_OFFSET,
    ]


def test_options_invalid_message() -> None:
    """The exception message lists the field and the code of every error."""
    with pytest.raises(OptionsInvalid, match="reminders: invalid_line, reminders: unknown_marker"):
        parse_reminder_lines("garbage\n0 | {nope}")


def test_field_error_default_placeholders_are_not_shared() -> None:
    """Each error has its own placeholders dictionary."""
    first = FieldError("a", "b")
    second = FieldError("a", "b")
    first.placeholders["x"] = "1"

    assert not second.placeholders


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


@pytest.mark.parametrize("left", ["15min", "0h15", "+15", "-15 min", "1d2h", "-1d12h", "4h05", "2 j", "1j2h30"])
def test_parse_reminder_lines_accepts_the_notations(left: str) -> None:
    """The same parser serves the form: the offset of the rule is the value in minutes."""
    rules = parse_reminder_lines(f"{left} | x")

    assert rules == [ReminderRule(parse_duration_minutes(left) or 0, "x")]
    assert parse_duration_minutes(left) is not None


def test_parse_reminder_lines_mixed_notations_sorted_by_minutes() -> None:
    """Lines in several notations are sorted on the value in minutes."""
    rules = parse_reminder_lines("1d | a\n0 | b\n-1d12h | c\n2h | d\n-15 min | e\n4h35 | f")

    assert [rule.offset for rule in rules] == [-2160, -15, 0, 120, 275, 1440]
    assert [rule.text for rule in rules] == ["c", "e", "b", "d", "f", "a"]


@pytest.mark.parametrize("line", ["9" * 19 + " | x", "9" * 19 + "min | x", "1d" + "9" * 19 + "h | x"])
def test_parse_reminder_lines_huge_numbers_are_unreadable_not_out_of_bounds(line: str) -> None:
    """A number of 19 digits or more is an invalid line (never an exception), unlike 18 digits, out of bounds."""
    assert _errors_of(line, parse_reminder_lines) == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": line})]
    errors = _errors_of("9" * 18 + " | x", parse_reminder_lines)
    assert [error.code for error in errors] == [ERROR_INVALID_OFFSET]


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("15min | a\n0h15 | b", "15min"),
        ("2h | a\n1h60 | b", "2h"),
        ("1d | a\n1j | b", "1d"),
        ("1440 | a\n1d | b", "1d"),
        ("15 | a\n+15min | b", "15min"),
        ("-15 | a\n- 15 min | b", "-15min"),
    ],
)
def test_parse_reminder_lines_duplicates_across_notations(text: str, shown: str) -> None:
    """The same value in minutes written two ways is a duplicate, shown in the canonical notation."""
    assert _errors_of(text, parse_reminder_lines) == [
        FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": shown})
    ]


@pytest.mark.parametrize(
    ("line", "shown"),
    [
        ("-7d1min | x", "-7d1min"),
        ("7d1min | x", "7d1min"),
        ("-8d | x", "-8d"),
        ("8d | x", "8d"),
        ("10081 | x", "7d1min"),
    ],
)
def test_parse_reminder_lines_out_of_bounds_in_any_notation(line: str, shown: str) -> None:
    """The bounds apply to the value in minutes, whatever the notation; the message reads like the form."""
    assert _errors_of(line, parse_reminder_lines) == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": shown})
    ]


@pytest.mark.parametrize(
    ("line", "offset"), [("-7d | x", -10080), ("-7 d | x", -10080), ("7d | x", 10080), ("7j | x", 10080)]
)
def test_parse_reminder_lines_bounds_in_days_are_included(line: str, offset: int) -> None:
    """The limits of 7 days before and 7 days after are accepted in days too."""
    assert parse_reminder_lines(line) == [ReminderRule(offset, "x")]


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


def test_reminder_lines_round_trip_on_the_whole_range() -> None:
    """One line written by the form is read back to the same stored rule, for every offset the options accept."""
    for minutes in range(OFFSET_MIN, OFFSET_MAX + 1):
        stored = [{"offset": minutes, "text": "t"}]
        rules = parse_reminder_lines(format_reminder_lines(stored))
        assert [{"offset": rule.offset, "text": rule.text} for rule in rules] == stored, minutes


def test_all_day_lines_round_trip_on_the_whole_range() -> None:
    """One all-day line written by the form is read back to the same stored rule, for every accepted day count."""
    for days in range(DAYS_MIN, DAYS_MAX + 1):
        stored = [{"days": days, "text": "t"}]
        rules = parse_all_day_lines(format_all_day_lines(stored))
        assert [{"days": rule.days, "text": rule.text} for rule in rules] == stored, days


def test_round_trip_through_the_lines_keeps_every_offset() -> None:
    """Writing then parsing a field holding many notations keeps the stored numbers and is stable."""
    stored = [
        {"offset": minutes, "text": f"t{minutes}"} for minutes in (-10080, -2160, -90, -15, 0, 5, 245, 1470, 10080)
    ]

    text = format_reminder_lines(stored)
    rules = parse_reminder_lines(text)

    assert [{"offset": rule.offset, "text": rule.text} for rule in rules] == stored
    assert format_reminder_lines([{"offset": rule.offset, "text": rule.text} for rule in rules]) == text


# --- all-day reminder lines ------------------------------------------------------------------------------------------


def test_parse_all_day_lines_sorts_by_days_descending() -> None:
    """The farthest reminder comes first."""
    rules = parse_all_day_lines("0 | today\n2 | in two days\n1 | tomorrow")

    assert rules == [AllDayRule(2, "in two days"), AllDayRule(1, "tomorrow"), AllDayRule(0, "today")]


@pytest.mark.parametrize(
    ("value", "ok", "shown"),
    [(-1, False, "-1d"), (0, True, "0"), (7, True, "7d"), (8, False, "8d"), (61, False, "61d")],
)
def test_parse_all_day_lines_bounds(value: int, ok: bool, shown: str) -> None:
    """Days run from 0 to 7, both included; the error shows the value in the canonical notation."""
    if ok:
        assert parse_all_day_lines(f"{value} | x")[0].days == value
    else:
        assert _errors_of(f"{value} | x", parse_all_day_lines) == [
            FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": shown})
        ]


@pytest.mark.parametrize(
    ("line", "days", "ok"),
    [("7d | x", 7, True), ("7j | x", 7, True), ("7 D | x", 7, True), ("8d | x", 8, False), ("8j | x", 8, False)],
)
def test_parse_all_day_lines_bounds_in_days_notation(line: str, days: int, ok: bool) -> None:
    """The limit of 7 days is the same written ``<n>d`` or ``<n>j``; one day more is ``invalid_days``."""
    if ok:
        assert parse_all_day_lines(line) == [AllDayRule(days, "x")]
    else:
        assert _errors_of(line, parse_all_day_lines) == [
            FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": f"{days}d"})
        ]


def test_parse_all_day_lines_other_errors() -> None:
    """Duplicates, an empty field and a bad line carry the code of the all-day field."""
    assert _errors_of("1 | a\n1 | b", parse_all_day_lines) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_DUPLICATE_DAYS, {"value": "1d"})
    ]
    assert _errors_of("", parse_all_day_lines) == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]
    assert _errors_of("tomorrow", parse_all_day_lines) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": "tomorrow"})
    ]


@pytest.mark.parametrize(
    ("line", "days"),
    [
        ("2 | x", 2),
        ("2d | x", 2),
        ("2j | x", 2),
        ("2 J | x", 2),
        ("2 D | x", 2),
        ("+1 | x", 1),
        ("+1d | x", 1),
        ("0d | x", 0),
        ("0j | x", 0),
        ("007d | x", 7),
        ("  3  d  | x", 3),
    ],
)
def test_parse_all_day_lines_accepted_forms(line: str, days: int) -> None:
    """A day count is a bare number or ``<n>d`` (``j`` too), with any spaces and case, and an optional ``+``."""
    assert parse_all_day_lines(line) == [AllDayRule(days, "x")]


@pytest.mark.parametrize(
    "left", ["2h", "5min", "1d2h", "1d2h30", "4h35", "2h5", "d", "j", "-", "1.5d", "2days", "2 jours"]
)
def test_parse_all_day_lines_refuses_hours_and_minutes(left: str) -> None:
    """Hours, minutes and anything else than days make an unreadable line, quoted in the placeholder."""
    line = f"{left} | x"

    assert _errors_of(line, parse_all_day_lines) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": line})
    ]


@pytest.mark.parametrize("text", ["1 | a\n1d | b", "1d | a\n1j | b", "1j | a\n+1 | b", "0 | a\n0d | b"])
def test_parse_all_day_lines_duplicates_across_notations(text: str) -> None:
    """The same number of days in two notations is a duplicate."""
    errors = _errors_of(text, parse_all_day_lines)

    assert [error.code for error in errors] == [ERROR_DUPLICATE_DAYS]


# --- formatting and round trip ---------------------------------------------------------------------------------------


def test_format_reminder_lines_canonical_order() -> None:
    """Stored rules are written ascending by offset, malformed ones skipped."""
    rules = [
        {"offset": 0, "text": "Now"},
        {"offset": -15, "text": "Soon"},
        {"offset": "5", "text": "bad"},
        {"offset": True, "text": "bad"},
        {"offset": 7, "text": 3},
        {"text": "no offset"},
    ]

    assert format_reminder_lines(rules) == "-15min | Soon\n0 | Now"


def test_format_all_day_lines_canonical_order() -> None:
    """Stored all-day rules are written with the largest number of days first."""
    rules = [{"days": 0, "text": "Today"}, {"days": 2, "text": "Later"}, {"days": 1, "text": "Tomorrow"}]

    assert format_all_day_lines(rules) == "2d | Later\n1d | Tomorrow\n0 | Today"


def test_format_of_nothing_is_empty() -> None:
    """No rule gives an empty field."""
    assert not format_reminder_lines([])
    assert not format_all_day_lines(iter(()))


def test_round_trip_timed() -> None:
    """Formatting then parsing gives the same rules, and formatting again the same text."""
    stored = [
        {"offset": 0, "text": "Now {event_name}"},
        {"offset": -1440, "text": "Tomorrow: {event_name} at {event_start}"},
    ]

    text = format_reminder_lines(stored)
    rules = parse_reminder_lines(text)

    assert rules == [
        ReminderRule(-1440, "Tomorrow: {event_name} at {event_start}"),
        ReminderRule(0, "Now {event_name}"),
    ]
    assert format_reminder_lines([{"offset": rule.offset, "text": rule.text} for rule in rules]) == text


def test_round_trip_all_day() -> None:
    """Formatting then parsing all-day rules gives the same rules."""
    stored = [{"days": 0, "text": "Today"}, {"days": 7, "text": "In a week"}]

    rules = parse_all_day_lines(format_all_day_lines(stored))

    assert rules == [AllDayRule(7, "In a week"), AllDayRule(0, "Today")]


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


def test_validate_general_ok() -> None:
    """Valid recipients and expiries give no error."""
    user_input = {
        CONF_RECIPIENTS: ["alice", "notify.bob"],
        CONF_FALLBACK_RECIPIENTS: ["carol"],
        CONF_EXPIRY_MINUTES: "30min",
        CONF_MISSED_EXPIRY_MINUTES: "1d",
    }

    assert not validate_general(user_input)


@pytest.mark.parametrize("user_input", [{}, {CONF_RECIPIENTS: []}, {CONF_RECIPIENTS: "alice"}, {CONF_RECIPIENTS: None}])
def test_validate_general_no_recipients(user_input: dict[str, Any]) -> None:
    """Without a list of recipients there is one error; the expiry fields are optional."""
    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


@pytest.mark.parametrize("names", [[""], ["   "], ["notify."], ["  ", "notify."]])
def test_validate_general_blank_recipient_names_are_no_recipients(names: list[str]) -> None:
    """A recipient list holding only blank names is the same as no recipient."""
    assert validate_general({CONF_RECIPIENTS: names}) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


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


def test_validate_general_valid_slugs_are_accepted() -> None:
    """Letters, digits and underscores are valid, in any case, with or without ``notify.``."""
    user_input = {CONF_RECIPIENTS: ["Mobile_App_2", "notify.a1"], CONF_FALLBACK_RECIPIENTS: ["_x_"]}

    assert not validate_general(user_input)


def test_validate_general_reports_each_invalid_service() -> None:
    """Every invalid name has its own error, recipients first."""
    user_input = {CONF_RECIPIENTS: ["ok", "a b", "c.d"], CONF_FALLBACK_RECIPIENTS: ["é"]}

    assert validate_general(user_input) == [
        FieldError(CONF_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "a b"}),
        FieldError(CONF_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "c.d"}),
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_INVALID_SERVICE, {"service": "é"}),
    ]


def test_validate_general_blank_names_are_not_invalid() -> None:
    """Blank names are dropped before the check: they are not reported as invalid services."""
    user_input = {CONF_RECIPIENTS: ["alice", " ", "notify."], CONF_FALLBACK_RECIPIENTS: ["", "carol"]}

    assert not validate_general(user_input)


def test_validate_general_overlap_is_computed_on_cleaned_lists() -> None:
    """``Notify.A`` as a recipient and ``a`` as a fallback overlap, reported once even when repeated."""
    user_input = {CONF_RECIPIENTS: ["Notify.A", "notify.a"], CONF_FALLBACK_RECIPIENTS: ["a", "A", "notify.a"]}

    assert validate_general(user_input) == [
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "a"}),
    ]


def test_validate_general_no_recipients_is_computed_on_cleaned_list() -> None:
    """Recipients that clean up to nothing are no recipients, even with a valid fallback."""
    user_input = {CONF_RECIPIENTS: [" ", "notify."], CONF_FALLBACK_RECIPIENTS: ["carol"]}

    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


def test_validate_general_fallback_without_recipients() -> None:
    """Both errors apply when there is a fallback but no recipient (no overlap possible)."""
    assert validate_general({CONF_FALLBACK_RECIPIENTS: ["carol"]}) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


EXPIRY_KEYS = [CONF_EXPIRY_MINUTES, CONF_MISSED_EXPIRY_MINUTES]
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


@pytest.mark.parametrize("key", EXPIRY_KEYS)
@pytest.mark.parametrize(
    "value", ["6min", "30min", "2h", "1h30", "1d", "1j", "7d", "7 D", "10080min", "168h", "6 MIN", "6d23h59"]
)
def test_validate_general_expiry_ok(key: str, value: str) -> None:
    """Both expiry fields accept 6 minutes to 7 days, inclusive, in any notation."""
    assert not validate_general({CONF_RECIPIENTS: ["alice"], key: value})


@pytest.mark.parametrize("key", EXPIRY_KEYS)
@pytest.mark.parametrize("value", ["5min", "0min", "0h", "0d", "8d", "7d1min", "169h", "10081min", "99d"])
def test_validate_general_expiry_out_of_bounds(key: str, value: str) -> None:
    """A readable duration outside 6 minutes to 7 days is ``invalid_expiry``, with the bounds as placeholders."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], key: value})

    assert errors == [FieldError(key, ERROR_INVALID_EXPIRY, EXPIRY_BOUNDS)]


@pytest.mark.parametrize("key", EXPIRY_KEYS)
@pytest.mark.parametrize(
    "value", ["15", "30", "0", "-15min", "+15min", "-1d", "", "   ", "abc", "1.5h", "1x", None, 30, 0.5, True]
)
def test_validate_general_expiry_unreadable(key: str, value: Any) -> None:
    """A bare number, a sign, an empty value or any other unreadable value is ``invalid_duration`` (no placeholder)."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], key: value})

    assert errors == [FieldError(key, ERROR_INVALID_DURATION)]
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

TIMED = "-15 | before\n0 | start"
ALL_DAY = "1 | tomorrow\n0 | today"
NOTIFY = KindMode.NOTIFY
IGNORE = KindMode.IGNORE


def _timed_input(reminders: str | None = TIMED, mode: Any = NOTIFY) -> dict[str, Any]:
    """Return the submitted values of the timed events form."""
    return {CONF_TIMED_MODE: mode, CONF_REMINDERS: reminders}


def _all_day_input(all_day: str | None = ALL_DAY, mode: Any = NOTIFY) -> dict[str, Any]:
    """Return the submitted values of the all-day events form."""
    return {CONF_ALL_DAY_MODE: mode, CONF_ALL_DAY_REMINDERS: all_day}


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ok(missed_enabled: bool) -> None:
    """Rules with a start step are valid whether notices are enabled or not."""
    assert not validate_timed(_timed_input(), missed_enabled)


def test_validate_timed_missed_requires_the_start_step() -> None:
    """With notices enabled, a timed rule at offset 0 is required."""
    errors = validate_timed(_timed_input("-15 | before\n30 | after"), missed_enabled=True)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


def test_validate_timed_missed_disabled_needs_no_start_step() -> None:
    """Without notices, no entry is required at 0."""
    assert not validate_timed(_timed_input("-15 | x"), missed_enabled=False)


@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
@pytest.mark.parametrize("reminders", ["garbage", "", None, "-15 | x", "bad\n-5 | x"])
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_timed_ignored_skips_parsing_and_the_start_rule(
    mode: Any, reminders: Any, missed_enabled: bool
) -> None:
    """When timed events are ignored, the field is neither parsed nor held to the missed-start rule."""
    assert not validate_timed(_timed_input(reminders, mode), missed_enabled)


def test_validate_timed_ignored_without_the_field() -> None:
    """The reminders field may be absent altogether when timed events are ignored."""
    assert not validate_timed({CONF_TIMED_MODE: "ignore"}, missed_enabled=True)


@pytest.mark.parametrize("reminders", ["", None])
def test_validate_timed_empty_field_when_notified(reminders: Any) -> None:
    """An empty or absent timed field is a single ``no_reminders`` error (no missed error on top)."""
    expected = [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]

    assert validate_timed(_timed_input(reminders), missed_enabled=True) == expected
    assert validate_timed({CONF_TIMED_MODE: "notify"}, missed_enabled=True) == expected


def test_validate_timed_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the field is checked."""
    assert validate_timed({CONF_REMINDERS: ""}, missed_enabled=True) == [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_timed_line_errors_come_with_the_missed_rule() -> None:
    """Line errors are returned alongside the missed rule of the valid lines."""
    errors = validate_timed(_timed_input("bad\n-5 | x"), missed_enabled=True)

    assert [(error.field, error.code) for error in errors] == [
        (CONF_REMINDERS, ERROR_INVALID_LINE),
        (CONF_REMINDERS, ERROR_MISSED_REQUIRES_START),
    ]


@pytest.mark.parametrize("start", ["0", "0min", "0h", "0d", "+0", "-0", "0j", "0h0", "0 min"])
def test_validate_timed_missed_start_in_any_notation(start: str) -> None:
    """The start step is the offset 0, however it is written."""
    assert not validate_timed(_timed_input(f"-15min | before\n{start} | start"), missed_enabled=True)


@pytest.mark.parametrize("reminders", ["15min | x", "1h | x", "-1d | x"])
def test_validate_timed_missed_requires_start_with_durations(reminders: str) -> None:
    """A duration that is not zero does not satisfy the start requirement."""
    errors = validate_timed(_timed_input(reminders), missed_enabled=True)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


def test_validate_timed_duration_errors_use_the_readable_value() -> None:
    """Out-of-bounds and duplicate offsets are shown in the notation of the form."""
    errors = validate_timed(_timed_input("8d | a\n0 | b\n0h | c"), missed_enabled=True)

    assert errors == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": "8d"}),
        FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": "0"}),
    ]


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_all_day_ok(timed_mode: KindMode, missed_enabled: bool) -> None:
    """Rules with a day-zero step are valid, whatever the mode of the timed events."""
    assert not validate_all_day(_all_day_input(), missed_enabled, timed_mode)


@pytest.mark.parametrize("timed_mode", [NOTIFY, IGNORE])
def test_validate_all_day_missed_requires_day_zero(timed_mode: KindMode) -> None:
    """With notices enabled and all-day events notified, a rule at 0 days is required."""
    errors = validate_all_day(_all_day_input("2 | in two\n1 | tomorrow"), missed_enabled=True, timed_mode=timed_mode)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)]


def test_validate_all_day_missed_disabled_needs_no_day_zero() -> None:
    """Without notices, no entry is required at 0 days."""
    assert not validate_all_day(_all_day_input("1 | x"), missed_enabled=False, timed_mode=NOTIFY)


@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
@pytest.mark.parametrize("all_day", ["garbage", "", None, "1 | x", "99 | x"])
def test_validate_all_day_ignored_skips_parsing_and_the_day_zero_rule(mode: Any, all_day: Any) -> None:
    """When all-day events are ignored (timed ones notified), the field is neither parsed nor checked."""
    assert not validate_all_day(_all_day_input(all_day, mode), missed_enabled=True, timed_mode=NOTIFY)


@pytest.mark.parametrize("mode", [IGNORE, "ignore"])
@pytest.mark.parametrize("all_day", ["garbage", "", None, ALL_DAY])
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_all_day_both_ignored_is_nothing_to_notify(mode: Any, all_day: Any, missed_enabled: bool) -> None:
    """Ignoring both kinds is refused on the mode field of the all-day page, and only the mode is reported."""
    errors = validate_all_day(_all_day_input(all_day, mode), missed_enabled, IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]


def test_validate_timed_ignoring_timed_alone_is_not_an_error() -> None:
    """``nothing_to_notify`` belongs to the all-day page: the timed page, alone, never reports it."""
    assert not validate_timed(_timed_input(None, IGNORE), missed_enabled=True)


def test_validate_all_day_all_day_notified_with_timed_ignored_is_valid() -> None:
    """Notifying all-day events is enough when timed events are ignored."""
    assert not validate_all_day(_all_day_input(), missed_enabled=True, timed_mode=IGNORE)


def test_validate_all_day_empty_field_when_notified() -> None:
    """An empty all-day field is a single ``no_reminders`` error when all-day events are notified."""
    expected = [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]

    assert validate_all_day(_all_day_input(""), missed_enabled=True, timed_mode=NOTIFY) == expected
    assert validate_all_day(_all_day_input(None), missed_enabled=True, timed_mode=NOTIFY) == expected


def test_validate_all_day_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the all-day field is checked."""
    errors = validate_all_day({CONF_ALL_DAY_REMINDERS: ""}, missed_enabled=False, timed_mode=IGNORE)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_string_mode_is_notify() -> None:
    """The mode may be the plain string stored in the entry."""
    errors = validate_all_day(_all_day_input("", "notify"), missed_enabled=True, timed_mode=NOTIFY)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_all_day_line_errors_come_with_the_missed_rule() -> None:
    """Line errors are returned, alongside the missed rule of the valid lines."""
    errors = validate_all_day(_all_day_input("99 | x\n2 | y"), missed_enabled=True, timed_mode=NOTIFY)

    assert [(error.field, error.code) for error in errors] == [
        (CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS),
        (CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0),
    ]


@pytest.mark.parametrize("day_zero", ["0", "0d", "0j", "0 D", "+0"])
def test_validate_all_day_missed_day_zero_in_any_notation(day_zero: str) -> None:
    """The all-day start step is 0 days, however it is written."""
    assert not validate_all_day(
        _all_day_input(f"1d | tomorrow\n{day_zero} | today"), missed_enabled=True, timed_mode=NOTIFY
    )


@pytest.mark.parametrize("left", ["2h", "5min", "1d2h"])
def test_validate_all_day_refuses_hours_and_minutes(left: str) -> None:
    """Hours and minutes are an invalid line in the all-day field, and they do not count as the day-zero rule."""
    errors = validate_all_day(_all_day_input(f"{left} | x"), missed_enabled=True, timed_mode=NOTIFY)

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


@pytest.mark.parametrize("key", [CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT, CONF_MISSED_TEXT])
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
    """Each global text must be non-empty, short enough and a valid template."""
    assert validate_texts({key: value}) == [FieldError(key, code, placeholders)]


def test_validate_texts_reports_every_text() -> None:
    """One error per wrong text, in a fixed order."""
    errors = validate_texts({CONF_MISSED_TEXT: "{nope}", CONF_TITLE_TEXT: "", CONF_PAST_TEXT: "ok"})

    assert [error.field for error in errors] == [CONF_TITLE_TEXT, CONF_MISSED_TEXT]
