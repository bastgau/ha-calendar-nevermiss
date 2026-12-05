"""Tests of the parsing and validation of the options typed in the forms."""

from typing import Any

from custom_components.calendar_nevermiss.const import (
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    CONF_EXPIRY_HOURS,
    CONF_FALLBACK_RECIPIENTS,
    CONF_MISSED_EXPIRY_HOURS,
    CONF_MISSED_TEXT,
    CONF_ONGOING_TEXT,
    CONF_PAST_TEXT,
    CONF_RECIPIENTS,
    CONF_REMINDERS,
    CONF_TITLE_TEXT,
    TEXT_MAX_LEN,
    AllDayMode,
)
from custom_components.calendar_nevermiss.models import AllDayRule, ReminderRule
from custom_components.calendar_nevermiss.validation import (
    ERROR_DUPLICATE_DAYS,
    ERROR_DUPLICATE_OFFSET,
    ERROR_EMPTY_TEXT,
    ERROR_FALLBACK_OVERLAP,
    ERROR_INVALID_DAYS,
    ERROR_INVALID_EXPIRY,
    ERROR_INVALID_LINE,
    ERROR_INVALID_OFFSET,
    ERROR_INVALID_SERVICE,
    ERROR_INVALID_TEMPLATE,
    ERROR_MISSED_REQUIRES_DAY0,
    ERROR_MISSED_REQUIRES_START,
    ERROR_NO_RECIPIENTS,
    ERROR_NO_REMINDERS,
    ERROR_TEXT_TOO_LONG,
    ERROR_UNKNOWN_MARKER,
    FieldError,
    OptionsInvalid,
    format_all_day_lines,
    format_reminder_lines,
    normalize_service_name,
    parse_all_day_lines,
    parse_reminder_lines,
    validate_general,
    validate_rules,
    validate_texts,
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
    "line", ["no bar", "abc | text", "1.5 | text", " | text", "| text", "1 2 | text", "0x10 | text", "--5 | x"]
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
    ("value", "ok"), [(-40321, False), (-40320, True), (10080, True), (10081, False), (99999, False)]
)
def test_parse_reminder_lines_offset_bounds(value: int, ok: bool) -> None:
    """Offsets run from 28 days before to 7 days after the start, both included."""
    if ok:
        assert parse_reminder_lines(f"{value} | x")[0].offset == value
    else:
        assert _errors_of(f"{value} | x", parse_reminder_lines) == [
            FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": str(value)})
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


# --- all-day reminder lines ------------------------------------------------------------------------------------------


def test_parse_all_day_lines_sorts_by_days_descending() -> None:
    """The farthest reminder comes first."""
    rules = parse_all_day_lines("0 | today\n2 | in two days\n1 | tomorrow")

    assert rules == [AllDayRule(2, "in two days"), AllDayRule(1, "tomorrow"), AllDayRule(0, "today")]


@pytest.mark.parametrize(("value", "ok"), [(-1, False), (0, True), (60, True), (61, False)])
def test_parse_all_day_lines_bounds(value: int, ok: bool) -> None:
    """Days run from 0 to 60, both included."""
    if ok:
        assert parse_all_day_lines(f"{value} | x")[0].days == value
    else:
        assert _errors_of(f"{value} | x", parse_all_day_lines) == [
            FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": str(value)})
        ]


def test_parse_all_day_lines_other_errors() -> None:
    """Duplicates, an empty field and a bad line carry the code of the all-day field."""
    assert _errors_of("1 | a\n1 | b", parse_all_day_lines) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_DUPLICATE_DAYS, {"value": "1"})
    ]
    assert _errors_of("", parse_all_day_lines) == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]
    assert _errors_of("tomorrow", parse_all_day_lines) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": "tomorrow"})
    ]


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

    assert format_reminder_lines(rules) == "-15 | Soon\n0 | Now"


def test_format_all_day_lines_canonical_order() -> None:
    """Stored all-day rules are written with the largest number of days first."""
    rules = [{"days": 0, "text": "Today"}, {"days": 2, "text": "Later"}, {"days": 1, "text": "Tomorrow"}]

    assert format_all_day_lines(rules) == "2 | Later\n1 | Tomorrow\n0 | Today"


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
        CONF_EXPIRY_HOURS: 0.5,
        CONF_MISSED_EXPIRY_HOURS: 24,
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


@pytest.mark.parametrize("key", [CONF_EXPIRY_HOURS, CONF_MISSED_EXPIRY_HOURS])
@pytest.mark.parametrize(
    ("value", "ok"),
    [
        (0.09, False),
        (0.1, True),
        (0.5, True),
        (24, True),
        (168, True),
        (168.0, True),
        (168.01, False),
        (0, False),
        (-1, False),
        (True, False),
        ("1", False),
        (None, False),
    ],
)
def test_validate_general_expiry_bounds(key: str, value: Any, ok: bool) -> None:
    """Both expiry fields run from 0.1 to 168 hours, inclusive, and must be numbers."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], key: value})

    if ok:
        assert not errors
    else:
        assert errors == [FieldError(key, ERROR_INVALID_EXPIRY, {"min": "0.1", "max": "168"})]


def test_validate_general_reports_both_expiry_fields() -> None:
    """Each wrong expiry field has its own error."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_HOURS: 0, CONF_MISSED_EXPIRY_HOURS: 500})

    assert [error.field for error in errors] == [CONF_EXPIRY_HOURS, CONF_MISSED_EXPIRY_HOURS]


# --- validate_rules --------------------------------------------------------------------------------------------------

TIMED = "-15 | before\n0 | start"
ALL_DAY = "1 | tomorrow\n0 | today"


def _rules_input(reminders: str = TIMED, all_day: str = ALL_DAY, mode: Any = AllDayMode.NOTIFY) -> dict[str, Any]:
    """Return the submitted values of the reminders form."""
    return {CONF_REMINDERS: reminders, CONF_ALL_DAY_REMINDERS: all_day, CONF_ALL_DAY_MODE: mode}


@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_rules_ok(missed_enabled: bool) -> None:
    """Rules with a start step are valid whether notices are enabled or not."""
    assert not validate_rules(_rules_input(), missed_enabled)


def test_validate_rules_missed_requires_the_start_step() -> None:
    """With notices enabled, a timed rule at offset 0 is required."""
    errors = validate_rules(_rules_input(reminders="-15 | before\n30 | after"), missed_enabled=True)

    assert errors == [FieldError(CONF_REMINDERS, ERROR_MISSED_REQUIRES_START)]


def test_validate_rules_missed_requires_day_zero() -> None:
    """With notices enabled and all-day events notified, a rule at 0 days is required."""
    errors = validate_rules(_rules_input(all_day="2 | in two\n1 | tomorrow"), missed_enabled=True)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_MISSED_REQUIRES_DAY0)]


def test_validate_rules_both_missed_rules() -> None:
    """Both required entries missing give both errors."""
    errors = validate_rules(_rules_input(reminders="-15 | x", all_day="1 | x"), missed_enabled=True)

    assert [error.code for error in errors] == [ERROR_MISSED_REQUIRES_START, ERROR_MISSED_REQUIRES_DAY0]


def test_validate_rules_missed_disabled_needs_no_start_step() -> None:
    """Without notices, no entry is required at 0."""
    assert not validate_rules(_rules_input(reminders="-15 | x", all_day="1 | x"), missed_enabled=False)


@pytest.mark.parametrize("mode", [AllDayMode.IGNORE, "ignore"])
def test_validate_rules_all_day_ignored(mode: Any) -> None:
    """When all-day events are ignored, the all-day field is not checked at all."""
    assert not validate_rules(_rules_input(all_day="garbage", mode=mode), missed_enabled=True)
    assert not validate_rules(_rules_input(all_day="", mode=mode), missed_enabled=True)


def test_validate_rules_all_day_string_mode_is_notify() -> None:
    """The mode may be the plain string stored in the entry."""
    errors = validate_rules(_rules_input(all_day="", mode="notify"), missed_enabled=True)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_rules_empty_timed_field() -> None:
    """An empty or absent timed field is a single ``no_reminders`` error (no missed error on top)."""
    expected = [FieldError(CONF_REMINDERS, ERROR_NO_REMINDERS)]

    assert validate_rules(_rules_input(reminders=""), missed_enabled=True) == expected
    assert validate_rules({CONF_ALL_DAY_MODE: "ignore"}, missed_enabled=True) == expected
    assert validate_rules({CONF_REMINDERS: None, CONF_ALL_DAY_MODE: "ignore"}, missed_enabled=True) == expected


def test_validate_rules_mode_defaults_to_notify() -> None:
    """Without a mode the default (notify) applies, so the all-day field is checked."""
    errors = validate_rules({CONF_REMINDERS: TIMED}, missed_enabled=False)

    assert errors == [FieldError(CONF_ALL_DAY_REMINDERS, ERROR_NO_REMINDERS)]


def test_validate_rules_line_errors_are_reported_per_field() -> None:
    """Line errors of both fields are returned, alongside the missed rule of the valid lines."""
    errors = validate_rules(_rules_input(reminders="bad\n-5 | x", all_day="99 | x"), missed_enabled=True)

    assert [(error.field, error.code) for error in errors] == [
        (CONF_REMINDERS, ERROR_INVALID_LINE),
        (CONF_REMINDERS, ERROR_MISSED_REQUIRES_START),
        (CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS),
    ]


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
