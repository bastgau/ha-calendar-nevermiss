"""Tests of the parsing and validation of the options typed in the forms."""

from collections.abc import Callable
from typing import Any, NamedTuple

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
    format_all_day_reminders,
    format_days,
    format_duration_minutes,
    format_reminders,
    hide_options,
    parse_all_day_page,
    parse_days,
    parse_duration_minutes,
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

NOTIFY = KindMode.NOTIFY
IGNORE = KindMode.IGNORE
CAP = FILTER_TEXT_MAX_LEN
MISSING = object()


class Kind(NamedTuple):
    """What differs between the timed page and the all-day page, so that one test covers both."""

    mode: str
    list_field: str
    key: str
    box: str
    text: str
    missed_error: str
    in_list_error: str
    items: Callable[..., list[dict[str, str]]]
    parse_page: Callable[[Any], list[Any]]
    validate: Callable[..., list[FieldError]]


TIMED = Kind(
    CONF_TIMED_MODE,
    CONF_REMINDERS,
    "offset",
    FORM_START_REMINDER,
    FORM_START_TEXT,
    ERROR_MISSED_REQUIRES_START,
    ERROR_START_IN_LIST,
    timed_items,
    parse_timed_page,
    lambda user_input, *, missed, other: validate_timed(user_input, missed, all_day_mode=other),
)
ALL_DAY = Kind(
    CONF_ALL_DAY_MODE,
    CONF_ALL_DAY_REMINDERS,
    "days",
    FORM_SAME_DAY_REMINDER,
    FORM_SAME_DAY_TEXT,
    ERROR_MISSED_REQUIRES_DAY0,
    ERROR_SAME_DAY_IN_LIST,
    all_day_items,
    parse_all_day_page,
    lambda user_input, *, missed, other: validate_all_day(user_input, missed, timed_mode=other),
)
kinds = pytest.mark.parametrize("kind", [TIMED, ALL_DAY], ids=["timed", "all_day"])


def _page(
    kind: Kind, items: Any = MISSING, *, box: Any = True, text: Any = "start", mode: Any = NOTIFY
) -> dict[str, Any]:
    """Return the submitted values of a reminders page (one valid item and a ticked start box by default)."""
    if items is MISSING:
        items = kind.items(("1", "ok"))
    return {kind.mode: mode, kind.list_field: items, kind.box: box, kind.text: text}


def _errors(parser: Callable[[Any], Any], page: Any) -> list[FieldError]:
    """Return the errors a parser raises for a page."""
    with pytest.raises(OptionsInvalid) as raised:
        parser(page)
    return raised.value.errors


def _list_errors(kind: Kind, items: Any) -> list[FieldError]:
    """Return the errors of a page that holds only the list (the start box is not ticked)."""
    return _errors(kind.parse_page, {kind.list_field: items})


def _timed_list(items: Any) -> list[ReminderRule]:
    """Parse a timed page that holds only the list."""
    return parse_timed_page({CONF_REMINDERS: items})


def _all_day_list(items: Any) -> list[AllDayRule]:
    """Parse an all-day page that holds only the list."""
    return parse_all_day_page({CONF_ALL_DAY_REMINDERS: items})


def _codes(errors: list[FieldError]) -> list[tuple[str, str]]:
    """Return ``(field, code)`` of each error."""
    return [(error.field, error.code) for error in errors]


# --- the lists of reminders (both kinds) -----------------------------------------------------------------------------


@kinds
@pytest.mark.parametrize(
    "value", [None, "", "1 | text", 5, {"offset": "1", "text": "x"}], ids=lambda v: type(v).__name__
)
def test_a_value_that_is_not_a_list_is_an_empty_field(kind: Kind, value: Any) -> None:
    """Anything but a list reads as an empty field."""
    assert _list_errors(kind, value) == [FieldError(kind.list_field, ERROR_NO_REMINDERS)]


@kinds
def test_blank_items_and_non_mappings_are_skipped(kind: Kind) -> None:
    """Items that are not mappings, or blank, are left out; alone they leave the field empty."""
    blank = [
        {},
        {kind.key: "", "text": ""},
        {kind.key: " ", "text": " \n "},
        {kind.key: None, "text": None},
        "1 | x",
        5,
    ]
    assert _list_errors(kind, blank) == [FieldError(kind.list_field, ERROR_NO_REMINDERS)]
    rules = kind.parse_page(
        {kind.list_field: [*blank, {kind.key: "1", "text": "a"}, *blank, {kind.key: "2", "text": "b"}]}
    )
    assert sorted(rule.text for rule in rules) == ["a", "b"]


@kinds
@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        ("  ", ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{missed_by}", ERROR_UNKNOWN_MARKER, {"marker": "missed_by"}),
        ("{event_name", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["blank", "too_long", "unknown_marker", "missed_by", "invalid_template"],
)
def test_the_text_of_an_item_is_checked(kind: Kind, text: str, code: str, placeholders: dict[str, str]) -> None:
    """The text of an item must be non-empty, short enough and a valid template; the error is on the list field."""
    assert _list_errors(kind, [{kind.key: "1", "text": text}]) == [FieldError(kind.list_field, code, placeholders)]
    assert (
        kind.parse_page({kind.list_field: [{kind.key: "1", "text": "x" * TEXT_MAX_LEN}]})[0].text == "x" * TEXT_MAX_LEN
    )


@kinds
@pytest.mark.parametrize(
    ("duration", "text", "code", "placeholders"),
    [
        (MISSING, "hello", ERROR_INVALID_LINE, {"line": " | hello"}),
        ("  ", "hello", ERROR_INVALID_LINE, {"line": " | hello"}),
        ("abc", MISSING, ERROR_INVALID_LINE, {"line": "abc | "}),
        ("1", MISSING, ERROR_EMPTY_TEXT, {}),
        ("1", None, ERROR_EMPTY_TEXT, {}),
    ],
    ids=["no_duration", "blank_duration", "unreadable_duration_no_text", "no_text", "none_text"],
)
def test_half_an_item(kind: Kind, duration: Any, text: Any, code: str, placeholders: dict[str, str]) -> None:
    """A text alone or an unreadable duration is an invalid line; a valid duration alone is an empty text."""
    item = {k: v for k, v in ((kind.key, duration), ("text", text)) if v is not MISSING}

    assert _list_errors(kind, [item]) == [FieldError(kind.list_field, code, placeholders)]


@kinds
@pytest.mark.parametrize("left", ["0", "-0", "+0", "0d", " 0 "])
def test_a_zero_in_the_list_is_the_start_reminder_error(kind: Kind, left: str) -> None:
    """A 0 in the list is refused whatever the box says, without looking at its text, never as out of bounds."""
    items = [{kind.key: left, "text": "{nope}"}, {kind.key: "0", "text": ""}, {kind.key: "1", "text": "ok"}]

    for box in (True, False):
        errors = _errors(kind.parse_page, _page(kind, items, box=box))
        assert errors == [FieldError(kind.list_field, kind.in_list_error)] * 2


def test_timed_invalid_line_placeholder_is_one_short_line() -> None:
    """The invalid item is quoted stripped, on one line, and cut to 60 characters with an ellipsis."""
    errors = _list_errors(TIMED, timed_items(("  abc  ", "first \n  second\t\tthird")))
    assert errors == [FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": "abc | first second third"})]

    line = _list_errors(TIMED, timed_items(("x", "y" * 200)))[0].placeholders["line"]
    assert len(line) == 60
    assert line.endswith("…")


# --- timed reminders -------------------------------------------------------------------------------------------------


def test_timed_page_sorts_by_offset_and_cleans_the_text() -> None:
    """Rules come back ascending, mixed notations included; the text is stripped, a bar or a line break is text."""
    items = timed_items(("1d", "a | b"), ("1", "  b  "), ("-1d12h", "c"), ("2h", "d"), ("-15 min", "first\nsecond"))

    assert _timed_list(items) == [
        ReminderRule(-2160, "c"),
        ReminderRule(-15, "first\nsecond"),
        ReminderRule(1, "b"),
        ReminderRule(120, "d"),
        ReminderRule(1440, "a | b"),
    ]


@pytest.mark.parametrize("left", ["no bar | 0", "|", "abc", "1.5", "1d30", "--5"])
def test_timed_page_unreadable_duration_is_an_invalid_line(left: str) -> None:
    """A duration that cannot be read is an invalid line quoted as ``duration | text``."""
    assert _list_errors(TIMED, timed_items((left, "text"))) == [
        FieldError(CONF_REMINDERS, ERROR_INVALID_LINE, {"line": f"{left} | text"})
    ]


@pytest.mark.parametrize(
    ("minutes", "ok", "shown"),
    [
        (-10081, False, "-7d1min"),
        (-10080, True, "-7d"),
        (10080, True, "7d"),
        (10081, False, "7d1min"),
        (99999, False, "69d10h39"),
    ],
    ids=["7d1min_before", "7d_before", "7d_after", "7d1min_after", "far_after"],
)
def test_timed_page_offset_bounds(minutes: int, ok: bool, shown: str) -> None:
    """Offsets run from 7 days before to 7 days after, both included, in minutes or in the notation the form shows."""
    for left in (str(minutes), shown):
        if ok:
            assert _timed_list(timed_items((left, "x"))) == [ReminderRule(minutes, "x")]
        else:
            assert _list_errors(TIMED, timed_items((left, "x"))) == [
                FieldError(CONF_REMINDERS, ERROR_INVALID_OFFSET, {"value": shown})
            ]
    assert (OFFSET_MIN, OFFSET_MAX) == (-10080, 10080)


@pytest.mark.parametrize(
    ("lefts", "shown"),
    [(("15min", "0h15"), "15min"), (("1440", "1d"), "1d"), (("5", "+5"), "5min"), (("-15", "- 15 min"), "-15min")],
)
def test_timed_page_duplicates_across_notations(lefts: tuple[str, str], shown: str) -> None:
    """The same value in minutes written two ways is a duplicate, shown in the canonical notation."""
    items = timed_items((lefts[0], "a"), (lefts[1], "b"))

    assert _list_errors(TIMED, items) == [FieldError(CONF_REMINDERS, ERROR_DUPLICATE_OFFSET, {"value": shown})]


def test_timed_page_collects_every_error_in_item_order() -> None:
    """All the errors are reported together; the valid items do not hide them."""
    items = timed_items(("garbage", "x"), ("-5", "ok"), ("5", "{nope}"), ("-5", "dup"), ("99999", "far"), ("0", "z"))

    errors = _list_errors(TIMED, items)

    assert [error.code for error in errors] == [
        ERROR_INVALID_LINE,
        ERROR_UNKNOWN_MARKER,
        ERROR_DUPLICATE_OFFSET,
        ERROR_INVALID_OFFSET,
        ERROR_START_IN_LIST,
    ]
    with pytest.raises(OptionsInvalid, match="reminders: invalid_line, reminders: unknown_marker"):
        _timed_list(timed_items(("garbage", "x"), ("5", "{nope}")))


@pytest.mark.parametrize(
    ("left", "minutes"),
    [
        ("-15 min", -15),
        ("15min", 15),
        ("2 h", 120),
        ("4h35", 275),
        ("4 h 35", 275),
        ("6d", 8640),
        ("1d2h", 1560),
        ("1 d 2 h 30", 1590),
        ("-1d12h", -2160),
        ("15", 15),
        ("+15", 15),
        ("007", 7),
        ("  - 1 D 2 H 30 MIN ", -1590),
        ("4h5", 245),
        ("4h05", 245),
        ("1h60", 120),
        ("1d2h05", 1565),
        ("1d5min", 1445),
        ("0min", 0),
        ("0j", 0),
        ("6j", 8640),
        ("1j2h", 1560),
        ("9" * 18, int("9" * 18)),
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
        "min",
        "",
        "   ",
        "-",
        "+-5",
        "1.5h",
        "15m",
        "2 days",
        "1d2",
        "1h2h",
        "2h1d",
        "abc",
        "0x10",
        "٣",
        "9" * 19,
    ],
)
def test_parse_duration_minutes_refused_forms(left: str) -> None:
    """Anything outside the syntax is not a duration, and a number of 19 digits or more never reaches ``int``."""
    assert parse_duration_minutes(left) is None


@pytest.mark.parametrize(("left", "days"), [("2", 2), ("2d", 2), ("2 J", 2), ("+3", 3), ("007d", 7), ("0", 0)])
def test_parse_days_accepted_forms(left: str, days: int) -> None:
    """A day count is a bare number or ``<n>d`` (``j`` too), signed or not."""
    assert parse_days(left) == days


@pytest.mark.parametrize("left", ["", "-", "d", "2h", "5min", "1d2h", "1.5d", "2days", "9" * 19])
def test_parse_days_refused_forms(left: str) -> None:
    """Hours, minutes, words and numbers of 19 digits or more are not day counts."""
    assert parse_days(left) is None


@pytest.mark.parametrize(
    ("minutes", "text"),
    [
        (-15, "-15min"),
        (0, "0"),
        (1, "1min"),
        (60, "1h"),
        (125, "2h05"),
        (275, "4h35"),
        (-90, "-1h30"),
        (8640, "6d"),
        (1500, "1d1h"),
        (1505, "1d1h05"),
        (1470, "1d30min"),
        (10080, "7d"),
    ],
)
def test_format_duration_minutes_canonical_form(minutes: int, text: str) -> None:
    """The form writes the compact notation: sign ``-`` only, largest exact units, two-digit minutes after ``h``."""
    assert format_duration_minutes(minutes) == text


def test_format_days_canonical_form() -> None:
    """All-day counts are written ``<n>d``, and ``0`` for zero."""
    assert [format_days(days) for days in (2, 0, 7)] == ["2d", "0", "7d"]


def test_what_the_form_writes_is_read_back_on_the_whole_range() -> None:
    """Reading what the form writes gives back the stored value, for every offset and day count the options accept."""
    for minutes in range(OFFSET_MIN, OFFSET_MAX + 1):
        assert parse_duration_minutes(format_duration_minutes(minutes)) == minutes
    for days in range(DAYS_MIN, DAYS_MAX + 1):
        assert parse_days(format_days(days)) == days


# --- all-day reminders -----------------------------------------------------------------------------------------------


def test_all_day_page_sorts_by_days_descending() -> None:
    """The farthest reminder comes first."""
    rules = _all_day_list(all_day_items(("3", "three"), ("1d", "one"), ("2j", "two")))

    assert rules == [AllDayRule(3, "three"), AllDayRule(2, "two"), AllDayRule(1, "one")]


@pytest.mark.parametrize(
    ("days", "ok"), [(-1, False), (1, True), (7, True), (8, False), (61, False)], ids=["-1d", "1d", "7d", "8d", "61d"]
)
def test_all_day_page_bounds(days: int, ok: bool) -> None:
    """Days run from 1 to 7 in the list (0 is the box); the error shows the canonical notation."""
    for left in (str(days), f"{days}d"):
        if ok:
            assert _all_day_list(all_day_items((left, "x"))) == [AllDayRule(days, "x")]
        else:
            assert _list_errors(ALL_DAY, all_day_items((left, "x"))) == [
                FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_DAYS, {"value": f"{days}d"})
            ]


def test_all_day_page_refuses_hours_and_duplicates() -> None:
    """Hours and minutes are an invalid line; the same days in two notations is a duplicate."""
    assert _list_errors(ALL_DAY, all_day_items(("2h", "x"))) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_INVALID_LINE, {"line": "2h | x"})
    ]
    assert _list_errors(ALL_DAY, all_day_items(("1", "a"), ("1j", "b"))) == [
        FieldError(CONF_ALL_DAY_REMINDERS, ERROR_DUPLICATE_DAYS, {"value": "1d"})
    ]


# --- formatting of the stored rules ----------------------------------------------------------------------------------


def test_format_reminders_is_ascending_and_skips_the_start_rule_and_malformed_rules() -> None:
    """Stored rules become form items ascending by offset; the 0 rule (the box) and malformed rules are left out."""
    rules = [
        {"offset": 0, "text": "Now"},
        {"offset": -15, "text": "Soon"},
        {"offset": "5", "text": "bad"},
        {"offset": True, "text": "bad"},
        {"text": "no offset"},
        {"offset": 8},
        {"offset": 245, "text": "Later"},
    ]

    assert format_reminders(rules) == [{"offset": "-15min", "text": "Soon"}, {"offset": "4h05", "text": "Later"}]
    assert format_reminders([]) == []


def test_format_all_day_reminders_is_descending_and_skips_the_same_day_rule_and_malformed_rules() -> None:
    """Stored all-day rules become form items, farthest first; the 0 rule and malformed rules are left out."""
    rules = [
        {"days": 0, "text": "Today"},
        {"days": 2, "text": "Later"},
        {"days": 1, "text": "Tomorrow"},
        {"days": "1", "text": "bad"},
        {"days": False, "text": "bad"},
        {"offset": 3, "text": "wrong key"},
    ]

    assert format_all_day_reminders(rules) == [{"days": "2d", "text": "Later"}, {"days": "1d", "text": "Tomorrow"}]


STORED_PAGES = [
    (
        [{"offset": -15, "text": "a"}, {"offset": 0, "text": "start"}],
        [{"days": 1, "text": "a"}, {"days": 0, "text": "day"}],
    ),
    ([{"offset": -15, "text": "a"}], [{"days": 2, "text": "a"}]),
    ([{"offset": 0, "text": "start"}], [{"days": 0, "text": "day"}]),
]


@pytest.mark.parametrize(("timed", "all_day"), STORED_PAGES, ids=["defaults", "no_start", "only_start"])
def test_the_page_round_trip_through_the_form(timed: list[dict[str, Any]], all_day: list[dict[str, Any]]) -> None:
    """Showing stored rules (list without 0, box from the 0 rule) and submitting them untouched gives the same rules."""
    start = start_rule_text(timed, "offset")
    day = start_rule_text(all_day, "days")
    timed_page = {
        CONF_REMINDERS: format_reminders(timed),
        FORM_START_REMINDER: start is not None,
        FORM_START_TEXT: start or "default",
    }
    all_day_page = {
        CONF_ALL_DAY_REMINDERS: format_all_day_reminders(all_day),
        FORM_SAME_DAY_REMINDER: day is not None,
        FORM_SAME_DAY_TEXT: day or "default",
    }

    assert [{"offset": r.offset, "text": r.text} for r in parse_timed_page(timed_page)] == timed
    assert [{"days": r.days, "text": r.text} for r in parse_all_day_page(all_day_page)] == all_day


@pytest.mark.parametrize(
    ("rules", "item_key", "expected"),
    [
        ([{"offset": -15, "text": "a"}, {"offset": 0, "text": "start"}], "offset", "start"),
        ([{"days": 1, "text": "a"}, {"days": 0, "text": "today"}], "days", "today"),
        ([{"offset": -15, "text": "a"}], "offset", None),
        ([{"offset": 0, "text": "x"}], "days", None),
        ([{"offset": False, "text": "x"}], "offset", None),
        ([{"offset": 0}], "offset", None),
        ([5, "x", None], "offset", None),
        (None, "offset", None),
    ],
    ids=["timed", "all_day", "no_zero", "other_key", "bool", "no_text", "not_mappings", "none"],
)
def test_start_rule_text(rules: Any, item_key: str, expected: str | None) -> None:
    """The text of the stored start rule; ``None`` for anything that is not a list holding the integer 0 and a text."""
    assert start_rule_text(rules, item_key) == expected


# --- the start reminder box ------------------------------------------------------------------------------------------


def test_a_ticked_box_adds_the_zero_rule_with_its_stripped_text() -> None:
    """The box gives the rule at 0, between the negative and positive offsets (timed), after the days before (all-day)."""
    timed = parse_timed_page(_page(TIMED, timed_items(("30", "after"), ("-15", "before")), text="  Now \n "))
    all_day = parse_all_day_page(_page(ALL_DAY, all_day_items(("1", "tomorrow"), ("3", "in three")), text=" today "))

    assert timed == [ReminderRule(-15, "before"), ReminderRule(0, "Now"), ReminderRule(30, "after")]
    assert all_day == [AllDayRule(3, "in three"), AllDayRule(1, "tomorrow"), AllDayRule(0, "today")]


@kinds
@pytest.mark.parametrize("items", [None, [], [{"offset": "", "text": ""}]], ids=["none", "empty", "blank"])
def test_a_ticked_box_alone_is_one_rule(kind: Kind, items: Any) -> None:
    """A ticked box with an empty list is a page with one reminder."""
    rules = kind.parse_page(_page(kind, items))

    assert [(rule.text) for rule in rules] == ["start"]


@kinds
@pytest.mark.parametrize("box", [False, None, MISSING], ids=["false", "none", "absent"])
def test_an_unticked_box_adds_nothing_and_its_text_is_ignored(kind: Kind, box: Any) -> None:
    """An unticked or absent box adds nothing, and its text, wrong or not, is not checked."""
    for text in ("", "{nope}", "x" * (TEXT_MAX_LEN + 1), None):
        page = _page(kind, box=box, text=text)
        if box is MISSING:
            del page[kind.box]

        assert [rule.text for rule in kind.parse_page(page)] == ["ok"]


@kinds
@pytest.mark.parametrize(
    ("text", "code", "placeholders"),
    [
        (None, ERROR_EMPTY_TEXT, {}),
        ("   ", ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{missed_by}", ERROR_UNKNOWN_MARKER, {"marker": "missed_by"}),
        ("{", ERROR_INVALID_TEMPLATE, {}),
    ],
    ids=["none", "blank", "too_long", "missed_by", "invalid_template"],
)
def test_the_text_of_a_ticked_box_is_checked_on_the_text_field(
    kind: Kind, text: Any, code: str, placeholders: dict[str, str]
) -> None:
    """A wrong start text is an error of the text field, reported after those of the list."""
    errors = _errors(kind.parse_page, _page(kind, text=text))
    assert errors == [FieldError(kind.text, code, placeholders)]

    errors = _errors(kind.parse_page, _page(kind, kind.items(("bad", "x")), text="{nope}"))
    assert [error.field for error in errors] == [kind.list_field, kind.text]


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
        {CONF_RECIPIENTS: ["notify.alice"]},
        {CONF_RECIPIENTS: ["notify.alice"], CONF_FALLBACK_RECIPIENTS: ["Notify.Alice"]},
    ],
    ids=["full", "recipient_only", "overlap_is_on_exact_ids"],
)
def test_validate_general_ok(user_input: dict[str, Any]) -> None:
    """Recipients and expiries give no error; the expiry fields are optional."""
    assert not validate_general(user_input)


@pytest.mark.parametrize(
    "user_input",
    [
        {},
        {CONF_RECIPIENTS: []},
        {CONF_RECIPIENTS: "notify.alice"},
        {CONF_RECIPIENTS: [""]},
        {CONF_FALLBACK_RECIPIENTS: ["notify.c"]},
    ],
    ids=["absent", "empty_list", "not_a_list", "empty_name", "fallback_only"],
)
def test_validate_general_no_recipients(user_input: dict[str, Any]) -> None:
    """Without a usable list of recipients there is one ``no_recipients`` error."""
    assert validate_general(user_input) == [FieldError(CONF_RECIPIENTS, ERROR_NO_RECIPIENTS)]


def test_validate_general_fallback_overlap() -> None:
    """A fallback recipient that is also a recipient is an error, once per entity."""
    user_input = {
        CONF_RECIPIENTS: ["notify.alice", "notify.bob"],
        CONF_FALLBACK_RECIPIENTS: ["notify.alice", "notify.carol", "notify.bob", "notify.alice"],
    }

    assert validate_general(user_input) == [
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "notify.alice"}),
        FieldError(CONF_FALLBACK_RECIPIENTS, ERROR_FALLBACK_OVERLAP, {"service": "notify.bob"}),
    ]


@pytest.mark.parametrize("value", ["6min", "1h30", "1j", "7d", "168h", " 6 MIN ", "6d23h59"])
def test_validate_general_expiry_ok(value: str) -> None:
    """An expiry accepts 6 minutes to 7 days, inclusive, in any notation (both fields share one check)."""
    assert not validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: value})
    assert not validate_general({CONF_RECIPIENTS: ["alice"], CONF_MISSED_EXPIRY_MINUTES: value})


@pytest.mark.parametrize("value", ["5min", "0h", "8d", "7d1min", "10081min"])
def test_validate_general_expiry_out_of_bounds(value: str) -> None:
    """A readable duration outside 6 minutes to 7 days is ``invalid_expiry`` with the bounds."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], CONF_EXPIRY_MINUTES: value})

    assert errors == [FieldError(CONF_EXPIRY_MINUTES, ERROR_INVALID_EXPIRY, {"min": "6min", "max": "7d"})]


@pytest.mark.parametrize("value", ["15", "0", "-15min", "+15min", "", "abc", "1.5h", None, 30, True])
def test_validate_general_expiry_unreadable(value: Any) -> None:
    """A bare number, a sign, an empty value or anything unreadable is ``invalid_duration``."""
    errors = validate_general({CONF_RECIPIENTS: ["alice"], CONF_MISSED_EXPIRY_MINUTES: value})

    assert errors == [FieldError(CONF_MISSED_EXPIRY_MINUTES, ERROR_INVALID_DURATION)]


def test_validate_general_reports_every_field_recipients_first() -> None:
    """Recipient and expiry errors come in one call, each wrong field with its own error."""
    errors = validate_general({CONF_EXPIRY_MINUTES: "5min", CONF_MISSED_EXPIRY_MINUTES: "30"})

    assert _codes(errors) == [
        (CONF_RECIPIENTS, ERROR_NO_RECIPIENTS),
        (CONF_EXPIRY_MINUTES, ERROR_INVALID_EXPIRY),
        (CONF_MISSED_EXPIRY_MINUTES, ERROR_INVALID_DURATION),
    ]


# --- validate_timed and validate_all_day -----------------------------------------------------------------------------


@kinds
@pytest.mark.parametrize("missed_enabled", [True, False])
def test_validate_page_ok(kind: Kind, missed_enabled: bool) -> None:
    """A list and a ticked start box are valid whether notices are enabled or not, whatever the other kind does."""
    for other in (NOTIFY, IGNORE):
        assert not kind.validate(_page(kind), missed=missed_enabled, other=other)


@kinds
@pytest.mark.parametrize("box", [False, None, MISSING], ids=["unticked", "none", "absent"])
def test_validate_page_missed_requires_the_start_box(kind: Kind, box: Any) -> None:
    """With notices enabled the start box must be ticked, whatever the list holds; the error is on the box."""
    page = _page(kind, box=box)
    if box is MISSING:
        del page[kind.box]

    assert kind.validate(page, missed=True, other=NOTIFY) == [FieldError(kind.box, kind.missed_error)]
    assert not kind.validate(page, missed=False, other=NOTIFY)


@kinds
@pytest.mark.parametrize(
    "items", [[], None, "", [{"offset": "", "text": ""}]], ids=["empty", "none", "string", "blank"]
)
def test_validate_page_empty_list(kind: Kind, items: Any) -> None:
    """An empty list is fine with the box ticked; without it it is ``no_reminders``, with the missed error when notices are on."""
    assert not kind.validate(_page(kind, items), missed=True, other=NOTIFY)
    assert kind.validate(_page(kind, items, box=False), missed=False, other=NOTIFY) == [
        FieldError(kind.list_field, ERROR_NO_REMINDERS)
    ]
    assert kind.validate(_page(kind, items, box=False), missed=True, other=NOTIFY) == [
        FieldError(kind.list_field, ERROR_NO_REMINDERS),
        FieldError(kind.box, kind.missed_error),
    ]


@kinds
def test_validate_page_item_errors_come_with_the_missed_rule(kind: Kind) -> None:
    """Item errors are returned alongside the missed rule of the unticked box."""
    page = _page(kind, kind.items(("bad", "x"), ("2", "y")), box=False)

    assert _codes(kind.validate(page, missed=True, other=NOTIFY)) == [
        (kind.list_field, ERROR_INVALID_LINE),
        (kind.box, kind.missed_error),
    ]


@kinds
@pytest.mark.parametrize("text", [None, "   ", "x" * (TEXT_MAX_LEN + 1), "{nope}", "{"])
def test_validate_page_a_wrong_start_text_is_on_the_text_field(kind: Kind, text: Any) -> None:
    """A ticked box with a wrong text gives an error on the text field and no missed error; an unticked box ignores it."""
    errors = kind.validate(_page(kind, text=text), missed=True, other=NOTIFY)

    assert [error.field for error in errors] == [kind.text]
    assert not kind.validate(_page(kind, box=False, text=text), missed=False, other=NOTIFY)


@kinds
@pytest.mark.parametrize("mode", [IGNORE, "ignore"], ids=["enum", "string"])
@pytest.mark.parametrize("items", ["garbage", [{"offset": "bad", "days": "bad", "text": "x"}]], ids=["string", "bad"])
def test_validate_page_of_an_ignored_kind_is_not_checked(kind: Kind, mode: Any, items: Any) -> None:
    """An ignored kind is neither parsed nor held to the start rule or to its text, whatever the box says."""
    assert not kind.validate(_page(kind, items, box=False, text="{nope}", mode=mode), missed=True, other=NOTIFY)


@kinds
def test_validate_page_both_kinds_ignored_is_nothing_to_notify(kind: Kind) -> None:
    """Ignoring both kinds is refused on the mode field of the page that is validated, and only that error is reported."""
    page = _page(kind, "garbage", box=False, mode=IGNORE)

    for missed_enabled in (True, False):
        assert kind.validate(page, missed=missed_enabled, other=IGNORE) == [
            FieldError(kind.mode, ERROR_NOTHING_TO_NOTIFY)
        ]


# --- validate_texts --------------------------------------------------------------------------------------------------


def test_validate_texts_ok_and_missed_by_only_in_the_missed_text() -> None:
    """Absent texts are not checked; ``{missed_by}`` is known in the missed text only."""
    assert not validate_texts({})
    assert not validate_texts(
        {CONF_TITLE_TEXT: "{calendar_name}", CONF_ONGOING_TEXT: "{event_name}", CONF_MISSED_TEXT: "{missed_by}"}
    )
    for key in (CONF_TITLE_TEXT, CONF_ONGOING_TEXT, CONF_PAST_TEXT):
        assert validate_texts({key: "{missed_by}"}) == [FieldError(key, ERROR_UNKNOWN_MARKER, {"marker": "missed_by"})]


@pytest.mark.parametrize(
    ("value", "code", "placeholders"),
    [
        ("", ERROR_EMPTY_TEXT, {}),
        (None, ERROR_EMPTY_TEXT, {}),
        ("x" * (TEXT_MAX_LEN + 1), ERROR_TEXT_TOO_LONG, {"max": str(TEXT_MAX_LEN)}),
        ("{nope}", ERROR_UNKNOWN_MARKER, {"marker": "nope"}),
        ("{event_name", ERROR_INVALID_TEMPLATE, {}),
    ],
)
def test_validate_texts_errors(value: Any, code: str, placeholders: dict[str, str]) -> None:
    """A global text must be non-empty, short enough and a valid template."""
    assert validate_texts({CONF_PAST_TEXT: value}) == [FieldError(CONF_PAST_TEXT, code, placeholders)]


def test_validate_texts_reports_every_wrong_text_in_a_fixed_order() -> None:
    """One error per wrong text, in a fixed order."""
    errors = validate_texts({CONF_MISSED_TEXT: "{nope}", CONF_TITLE_TEXT: "", CONF_PAST_TEXT: "ok"})

    assert [error.field for error in errors] == [CONF_TITLE_TEXT, CONF_MISSED_TEXT]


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


VALID_COMBINATIONS = [
    _stored(),
    _stored(missed_enabled=False, reminders=NO_START_TIMED, all_day_reminders=NO_START_ALL_DAY),
    _stored(timed_mode="ignore", reminders=NO_START_TIMED),
    _stored(all_day_mode="ignore", all_day_reminders="garbage"),
]
VALID_IDS = ["valid", "missed_off", "timed_ignored", "all_day_ignored"]


@pytest.mark.parametrize("options", VALID_COMBINATIONS, ids=VALID_IDS)
def test_a_valid_combination_gives_no_error(options: dict[str, Any]) -> None:
    """Notices off, or a start entry on every notified kind (an ignored kind needs none): no error."""
    assert not validate_missed_enabled(options)
    assert not validate_combination(options)


@pytest.mark.parametrize(
    "options",
    [
        _stored(reminders=NO_START_TIMED),
        _stored(all_day_reminders=NO_START_ALL_DAY),
        _stored(reminders=[{"offset": False, "text": "x"}]),
        _stored(all_day_reminders="garbage"),
        _stored(timed_mode="ignore", reminders="garbage", all_day_reminders=NO_START_ALL_DAY),
        {},
    ],
    ids=["timed_missing", "all_day_missing", "bool_offset", "not_a_list", "other_kind_ignored", "defaults"],
)
def test_validate_missed_enabled_requires_a_start_entry_on_each_notified_kind(options: dict[str, Any]) -> None:
    """One error on ``missed_enabled`` however many entries are missing; a missing switch counts as on."""
    assert validate_missed_enabled(options) == [FieldError(CONF_MISSED_ENABLED, ERROR_MISSED_REQUIRES_ZERO)]


@pytest.mark.parametrize(
    ("overrides", "expected"),
    [
        ({"reminders": NO_START_TIMED}, [(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START)]),
        ({"all_day_reminders": NO_START_ALL_DAY}, [(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)]),
        (
            {"reminders": NO_START_TIMED, "all_day_reminders": NO_START_ALL_DAY},
            [(FORM_START_REMINDER, ERROR_MISSED_REQUIRES_START), (FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)],
        ),
        (
            {"reminders": NO_START_TIMED, "all_day_reminders": NO_START_ALL_DAY, "timed_mode": "ignore"},
            [(FORM_SAME_DAY_REMINDER, ERROR_MISSED_REQUIRES_DAY0)],
        ),
        ({"timed_mode": "ignore", "all_day_mode": "ignore"}, [(CONF_ALL_DAY_MODE, ERROR_NOTHING_TO_NOTIFY)]),
    ],
    ids=["timed", "all_day", "both", "one_ignored", "both_ignored"],
)
def test_validate_combination_reports_the_errors_on_the_fields(
    overrides: dict[str, Any], expected: list[tuple[str, str]]
) -> None:
    """A missing start entry is reported on its box, the timed one first; both kinds ignored is on the all-day mode."""
    assert _codes(validate_combination(_stored(**overrides))) == expected


# --- hide events and replace words -----------------------------------------------------------------------------------


def test_hide_words_are_cleaned_silently() -> None:
    """Blank words and duplicates are dropped without an error; the rest stays as typed (stripped), in order."""
    values = {"hidden_words": ["Poubelle", "", "  ", "poubelle ", "anniversaire", 4]}

    assert not validate_hide({})
    assert hide_options({}) == {"hidden_words": [], "hidden_pattern": ""}
    assert not validate_hide(values)
    assert hide_options(values)["hidden_words"] == ["Poubelle", "anniversaire"]


@pytest.mark.parametrize(("length", "valid"), [(CAP, True), (CAP + 1, False)])
def test_hide_word_length_cap(length: int, valid: bool) -> None:
    """A word of 200 characters is accepted (blanks around it do not count), one of 201 gives ``text_too_long``."""
    errors = validate_hide({"hidden_words": [f" {'a' * length} "]})

    assert errors == ([] if valid else [FieldError("hidden_words", ERROR_TEXT_TOO_LONG, {"max": "200"})])


def test_hide_pattern_is_stored_as_typed_and_a_blank_one_is_no_pattern() -> None:
    """A valid pattern keeps its spaces; a blank or non-string one is stored as an empty string."""
    pattern = " ^(sortir|rentrer) les poubelles$ "

    assert not validate_hide({"hidden_pattern": pattern})
    assert hide_options({"hidden_pattern": pattern})["hidden_pattern"] == pattern
    for blank in ("   ", None, 5):
        assert not validate_hide({"hidden_pattern": blank})
        assert hide_options({"hidden_pattern": blank})["hidden_pattern"] == ""


def test_hide_an_invalid_pattern_gives_the_error_message() -> None:
    """A pattern that does not compile gives ``invalid_pattern`` with Python's message in ``{error}``."""
    errors = validate_hide({"hidden_pattern": "("})
    error = errors[0]

    assert (error.field, error.code) == ("hidden_pattern", ERROR_INVALID_PATTERN)
    assert error.placeholders["error"].strip()


def test_hide_a_pattern_is_checked_for_its_length_before_it_is_compiled() -> None:
    """201 characters give ``text_too_long`` even when the pattern would not compile; 200 are accepted."""
    assert validate_hide({"hidden_pattern": "(" * (CAP + 1)}) == [
        FieldError("hidden_pattern", ERROR_TEXT_TOO_LONG, {"max": "200"})
    ]
    assert not validate_hide({"hidden_pattern": "a" * CAP})


@pytest.mark.parametrize("pattern", ["x|", ".*", "^$"])
def test_hide_a_pattern_that_matches_nothing_is_refused(pattern: str) -> None:
    """A pattern that also matches an empty text would hide everything."""
    assert validate_hide({"hidden_pattern": pattern}) == [FieldError("hidden_pattern", ERROR_PATTERN_MATCHES_EMPTY)]


@pytest.mark.parametrize("values", [{}, {"replacements": []}, {"replacements": "x"}])
def test_replacements_absent_or_not_a_list_are_valid(values: dict[str, Any]) -> None:
    """Nothing to replace is valid and stored as an empty list."""
    assert not validate_replacements(values)
    assert replacement_options(values) == {"replacements": []}


def test_replacements_are_stored_as_typed_in_order() -> None:
    """Spaces and order are kept, a missing replacement is empty, duplicates are accepted, junk rows are dropped."""
    values = {
        "replacements": [
            {"search": " - anniversaire", "replace": ""},
            {"search": "a"},
            {"search": "a", "replace": "b"},
            "not a mapping",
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


@pytest.mark.parametrize(
    ("item", "error"),
    [
        ({"search": "", "replace": "x"}, FieldError("replacements", ERROR_EMPTY_SEARCH)),
        ({"search": None, "replace": "x"}, FieldError("replacements", ERROR_EMPTY_SEARCH)),
        ({"search": "a" * (CAP + 1), "replace": ""}, FieldError("replacements", ERROR_TEXT_TOO_LONG, {"max": "200"})),
        ({"search": "a", "replace": "b" * (CAP + 1)}, FieldError("replacements", ERROR_TEXT_TOO_LONG, {"max": "200"})),
    ],
    ids=["empty_search", "none_search", "long_search", "long_replace"],
)
def test_a_wrong_replacement_is_refused_on_the_field(item: dict[str, Any], error: FieldError) -> None:
    """A row with no text to search, or a text over 200 characters (200 are accepted), is one error on the field."""
    assert validate_replacements({"replacements": [{"search": "ok", "replace": ""}, item]}) == [error]
    assert not validate_replacements({"replacements": [{"search": "a" * CAP, "replace": "b" * CAP}]})
