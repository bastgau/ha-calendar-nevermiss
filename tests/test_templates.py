"""Tests of the text templates: validation, rendering, humanised durations, dates and the marker context."""

from datetime import UTC, date, datetime, timedelta

from custom_components.calendar_nevermiss.templates import (
    ERROR_INVALID_TEMPLATE,
    ERROR_UNKNOWN_MARKER,
    KNOWN_MARKERS,
    MISSED_MARKERS,
    TemplateError,
    build_context,
    format_when,
    humanize_days,
    humanize_minutes,
    render,
    truncate,
    validate_template,
)
from custom_components.calendar_nevermiss.titles import TitleRules
import pytest

from .helpers import TZ, make_event

NOW = datetime(2027, 3, 10, 9, 0, tzinfo=TZ)


# --- validate_template -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "",
        "plain text",
        "{event_name} at {event_start} ({status})",
        "{{literal}}",
        "{{{event_name}}}",
        "{minutes_until}{days_until}",
    ],
)
def test_validate_template_ok(text: str) -> None:
    """Known markers, escaped braces and plain text are valid; every known marker is accepted."""
    validate_template(text)
    validate_template(" ".join(f"{{{marker}}}" for marker in KNOWN_MARKERS))


@pytest.mark.parametrize(
    ("text", "marker"), [("{nope}", "nope"), ("ok {event_name} then {other}", "other"), ("{missed_by}", "missed_by")]
)
def test_validate_template_unknown_marker(text: str, marker: str) -> None:
    """A well-formed name outside the allowed set is an unknown marker (``missed_by`` too, by default)."""
    with pytest.raises(TemplateError) as raised:
        validate_template(text)

    assert (raised.value.code, raised.value.marker) == (ERROR_UNKNOWN_MARKER, marker)
    assert marker in str(raised.value)


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "}",
        "{event_name",
        "{}",
        "{ event_name }",
        "{event_name:>10}",
        "{event_name!r}",
        "{event.name}",
        "{event_name[0]}",
        "{0}",
        "{{event_name}",
        "{event_name}}",
    ],
)
def test_validate_template_invalid(text: str) -> None:
    """A stray brace, an empty or padded group, a format spec or an attribute access is an invalid template."""
    with pytest.raises(TemplateError) as raised:
        validate_template(text)

    assert (raised.value.code, raised.value.marker) == (ERROR_INVALID_TEMPLATE, None)


def test_validate_template_missed_by_is_allowed_with_the_missed_markers() -> None:
    """``{missed_by}`` is valid when the missed markers are allowed."""
    validate_template("{event_name} {missed_by}", MISSED_MARKERS)


# --- render ----------------------------------------------------------------------------------------------------------

CONTEXT = {"event_name": "Dentist", "event_start": "09:00"}


@pytest.mark.parametrize(
    ("text", "context", "expected"),
    [
        ("Hello {event_name} at {event_start}!", CONTEXT, "Hello Dentist at 09:00!"),
        ("{{event_name}} {{{event_name}}}", CONTEXT, "{event_name} {Dentist}"),
        ("{event_description}[{missed_by}]", CONTEXT, "[]"),
        ("{unknown} {Event_name} {event_name", CONTEXT, "{unknown} {Event_name} {event_name"),
        ("{event_name}: {missed_by}", {"event_name": "x", "missed_by": "alice, bob"}, "x: alice, bob"),
        ("{event_name}", {"event_name": "{status}", "status": "future"}, "{status}"),
    ],
    ids=["markers", "escaped_braces", "missing_value_is_empty", "left_verbatim", "missed_by", "not_rendered_twice"],
)
def test_render(text: str, context: dict[str, str], expected: str) -> None:
    """A known marker is replaced, a missing value is empty, anything else is left verbatim, nothing is re-rendered."""
    assert render(text, context) == expected


# --- humanize, dates and truncation ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes", "french", "english"),
    [
        (-5, "0 min", "0 min"),
        (15, "15 min", "15 min"),
        (60, "1 h", "1 h"),
        (61, "1 h 1", "1 h 1 min"),
        (1439, "23 h 59", "23 h 59 min"),
        (1440, "1 jour", "1 day"),
        (1559, "1 jour 1 h", "1 day 1 h"),
        (2940, "2 jours 1 h", "2 days 1 h"),
    ],
)
def test_humanize_minutes(minutes: int, french: str, english: str) -> None:
    """Durations are written in French or English, dropping a zero part."""
    assert humanize_minutes(minutes, "fr") == french
    assert humanize_minutes(minutes, "en") == english


@pytest.mark.parametrize(
    ("days", "french", "english"), [(-3, "0 jour", "0 days"), (1, "1 jour", "1 day"), (2, "2 jours", "2 days")]
)
def test_humanize_days(days: int, french: str, english: str) -> None:
    """A day count uses the singular only for 1 (and 0 in French); French is any language starting with ``fr``."""
    assert humanize_days(days, "fr") == french
    assert humanize_days(days, "en") == english
    assert humanize_days(1, "FR") == humanize_days(1, "fr-CA") == "1 jour"
    assert humanize_days(1, "de") == humanize_days(1, "") == "1 day"


@pytest.mark.parametrize(
    ("instant", "all_day", "lang", "expected"),
    [
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), False, "fr", "10/03/2027 09:00"),
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), False, "en", "2027-03-10 09:00"),
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), True, "fr", "10/03/2027"),
        (datetime(2027, 7, 10, 7, 0, tzinfo=UTC), False, "en", "2027-07-10 09:00"),
    ],
    ids=["fr", "en", "all_day", "converted_to_the_time_zone"],
)
def test_format_when(instant: datetime, all_day: bool, lang: str, expected: str) -> None:
    """A date, or a date and a time, in the language and the time zone of Home Assistant."""
    assert format_when(instant, all_day, TZ, lang) == expected


@pytest.mark.parametrize(
    ("text", "limit", "expected"), [("abc", 3, "abc"), ("abcdef", 5, "abcd…"), ("abcdef", 1, "…"), ("abcdef", 0, "")]
)
def test_truncate(text: str, limit: int, expected: str) -> None:
    """A text that fits is unchanged; a longer one ends with an ellipsis and fits the limit."""
    assert truncate(text, limit) == expected


# --- build_context ---------------------------------------------------------------------------------------------------


def test_build_context_timed_event_before_start() -> None:
    """A timed event in the future gives the full context; the context holds exactly the known markers."""
    event = make_event(
        datetime(2027, 3, 10, 9, 30, tzinfo=TZ),
        datetime(2027, 3, 10, 10, 15, tzinfo=TZ),
        "Dentist",
        description="Card",
        location="Street",
    )

    context = build_context(event, NOW, TZ, "Family", "en")

    assert context == {
        "event_name": "Dentist",
        "event_date": "30 min",
        "event_start": "2027-03-10 09:30",
        "event_end": "2027-03-10 10:15",
        "event_description": "Card",
        "event_location": "Street",
        "calendar_name": "Family",
        "days_until": "0",
        "minutes_until": "30",
        "minutes_ago": "0",
        "status": "future",
    }
    assert set(context) == KNOWN_MARKERS
    assert set(build_context(event, NOW, TZ, "c", "en", ["alice", "bob"])) == MISSED_MARKERS
    assert build_context(event, NOW, TZ, "c", "en", ["alice", "bob"])["missed_by"] == "alice, bob"
    assert "missed_by" not in build_context(event, NOW, TZ, "c", "en", ())


@pytest.mark.parametrize(
    ("now", "status", "ago"),
    [
        (datetime(2027, 3, 10, 7, 59, 59, tzinfo=TZ), "future", "0"),
        (datetime(2027, 3, 10, 8, 0, tzinfo=TZ), "ongoing", "0"),
        (datetime(2027, 3, 10, 8, 59, 59, tzinfo=TZ), "ongoing", "60"),
        (datetime(2027, 3, 10, 11, 0, tzinfo=TZ), "past", "180"),
    ],
)
def test_build_context_status_and_minutes_after_the_start(now: datetime, status: str, ago: str) -> None:
    """The start is inclusive and the end exclusive; ``minutes_ago`` grows after the start and ``minutes_until`` is 0."""
    event = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=TZ), datetime(2027, 3, 10, 9, 0, tzinfo=TZ))

    context = build_context(event, now, TZ, "c", "en")

    assert (context["status"], context["minutes_ago"]) == (status, ago)


@pytest.mark.parametrize(
    ("day", "now", "days_until", "event_date", "status"),
    [
        (date(2027, 3, 12), NOW, "2", "2 days", "future"),
        (date(2027, 3, 10), NOW, "0", "0 days", "ongoing"),
        (date(2027, 3, 9), NOW, "-1", "1 day", "past"),
        # Late in the evening UTC is already tomorrow in Paris: days are calendar dates of the local time.
        (date(2027, 3, 11), datetime(2027, 3, 10, 23, 30, tzinfo=UTC), "0", "0 days", "ongoing"),
    ],
    ids=["future", "today", "yesterday", "local_date"],
)
def test_build_context_all_day_event(day: date, now: datetime, days_until: str, event_date: str, status: str) -> None:
    """An all-day event shows dates; days are calendar dates; ``event_end`` is the last day, inclusive."""
    context = build_context(make_event(day, all_day=True), now, TZ, "c", "en")

    assert (context["days_until"], context["event_date"], context["status"]) == (days_until, event_date, status)
    assert context["event_end"] == day.isoformat()
    three_days = make_event(date(2027, 3, 12), date(2027, 3, 15), all_day=True)
    assert build_context(three_days, now, TZ, "c", "fr")["event_end"] == "14/03/2027"


def test_build_context_minutes_are_rounded() -> None:
    """A partial minute is rounded to the nearest minute."""
    context = build_context(make_event(NOW + timedelta(minutes=10, seconds=40)), NOW, TZ, "c", "en")

    assert (context["minutes_until"], context["event_date"]) == ("11", "11 min")


def _paris(hour: int, minute: int, *, fold: int = 0) -> datetime:
    """Return an aware datetime of the autumn change day (2026-10-25) in Paris; 02:xx happens twice."""
    return datetime(2026, 10, 25, hour, minute, tzinfo=TZ, fold=fold)


@pytest.mark.parametrize(
    ("start", "end", "now", "status", "until", "ago"),
    [
        # Same time zone throughout: the first 02:xx is 00:xx UTC, the second one 01:xx UTC.
        (_paris(2, 40, fold=1), _paris(3, 10), _paris(2, 10), "future", "90", "0"),
        (_paris(2, 10), _paris(2, 20), _paris(2, 15, fold=1), "past", "0", "65"),
        (_paris(2, 10), _paris(2, 20, fold=1), _paris(2, 30), "ongoing", "0", "20"),
    ],
    ids=["future", "past", "ongoing"],
)
def test_build_context_across_the_autumn_fold(
    start: datetime, end: datetime, now: datetime, status: str, until: str, ago: str
) -> None:
    """The status and the minutes are exact elapsed times, even when the datetimes share a time zone."""
    context = build_context(make_event(start, end), now, TZ, "c", "en")

    assert (context["status"], context["minutes_until"], context["minutes_ago"]) == (status, until, ago)


def test_build_context_shows_the_replaced_title_only_in_the_name() -> None:
    """``event_name`` is the title after the replacements; description, location and the plain summary are untouched."""
    event = make_event(
        datetime(2027, 3, 10, 9, 30, tzinfo=TZ),
        summary="Bastien - anniversaire",
        description="Bastien - anniversaire at home",
    )
    replacing = TitleRules.from_options([], "", [{"search": " - anniversaire", "replace": ""}])
    hiding = TitleRules.from_options(["poubelle"], "", [])

    context = build_context(event, NOW, TZ, "Family", "en", titles=replacing)

    assert context["event_name"] == "Bastien"
    assert context["event_description"] == "Bastien - anniversaire at home"
    assert build_context(event, NOW, TZ, "c", "en", titles=hiding)["event_name"] == "Bastien - anniversaire"
