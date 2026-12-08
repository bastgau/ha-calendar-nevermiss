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
        "{event_name}",
        "{event_name} at {event_start} ({status})",
        "{{literal}}",
        "{{{event_name}}}",
        "{minutes_until}{minutes_ago}{days_until}",
        "{calendar_name}: {event_description} / {event_location} / {event_date} / {event_end}",
    ],
)
def test_validate_template_ok(text: str) -> None:
    """Known markers, escaped braces and plain text are valid."""
    validate_template(text)


@pytest.mark.parametrize(
    ("text", "marker"),
    [
        ("{nope}", "nope"),
        ("ok {event_name} then {other}", "other"),
        ("{missed_by}", "missed_by"),
        ("{Event_name}", None),
    ],
)
def test_validate_template_unknown_marker(text: str, marker: str | None) -> None:
    """A well-formed name outside the allowed set is an unknown marker (``missed_by`` too, by default)."""
    with pytest.raises(TemplateError) as raised:
        validate_template(text)

    if marker is None:
        assert raised.value.code == ERROR_INVALID_TEMPLATE
    else:
        assert raised.value.code == ERROR_UNKNOWN_MARKER
        assert raised.value.marker == marker
        assert marker in str(raised.value)


def test_validate_template_missed_by_allowed_with_missed_markers() -> None:
    """``{missed_by}`` is valid when the missed markers are allowed."""
    validate_template("{event_name} {missed_by}", MISSED_MARKERS)


@pytest.mark.parametrize(
    "text",
    [
        "{",
        "}",
        "{event_name",
        "event_name}",
        "{}",
        "{ event_name }",
        "{event_name:>10}",
        "{event_name!r}",
        "{event.name}",
        "{event_name[0]}",
        "{0}",
        "{a b}",
        "{{event_name}",
        "{event_name}}",
        "{{{{}",
    ],
)
def test_validate_template_invalid(text: str) -> None:
    """A stray brace, an empty or padded group, a format spec or an attribute access is an invalid template."""
    with pytest.raises(TemplateError) as raised:
        validate_template(text)

    assert raised.value.code == ERROR_INVALID_TEMPLATE
    assert raised.value.marker is None
    assert str(raised.value) == ERROR_INVALID_TEMPLATE


# --- render ----------------------------------------------------------------------------------------------------------


_RENDER_CONTEXT = {"event_name": "Dentist", "event_start": "09:00"}


@pytest.mark.parametrize(
    ("text", "context", "expected"),
    [
        ("{event_name}", _RENDER_CONTEXT, "Dentist"),
        ("Hello {event_name} at {event_start}!", _RENDER_CONTEXT, "Hello Dentist at 09:00!"),
        ("{event_name}{event_name}", _RENDER_CONTEXT, "DentistDentist"),
        ("{{event_name}}", _RENDER_CONTEXT, "{event_name}"),
        ("{{{event_name}}}", _RENDER_CONTEXT, "{Dentist}"),
        ("{{ and }}", _RENDER_CONTEXT, "{ and }"),
        ("{event_description}", _RENDER_CONTEXT, ""),
        ("[{missed_by}]", _RENDER_CONTEXT, "[]"),
        ("{unknown}", _RENDER_CONTEXT, "{unknown}"),
        ("{Event_name}", _RENDER_CONTEXT, "{Event_name}"),
        ("{event_name", _RENDER_CONTEXT, "{event_name"),
        ("no markers", _RENDER_CONTEXT, "no markers"),
        ("", _RENDER_CONTEXT, ""),
        # ``{missed_by}`` is replaced when the context holds it.
        ("{event_name}: {missed_by}", {"event_name": "x", "missed_by": "alice, bob"}, "x: alice, bob"),
        # A value that looks like a marker is not rendered again.
        ("{event_name}", {"event_name": "{status}", "status": "future"}, "{status}"),
    ],
)
def test_render(text: str, context: dict[str, str], expected: str) -> None:
    """A known marker is replaced, a missing value is empty, anything else is left verbatim, nothing is re-rendered."""
    assert render(text, context) == expected


# --- humanize --------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("minutes", "french", "english"),
    [
        (-5, "0 min", "0 min"),
        (0, "0 min", "0 min"),
        (1, "1 min", "1 min"),
        (15, "15 min", "15 min"),
        (59, "59 min", "59 min"),
        (60, "1 h", "1 h"),
        (61, "1 h 1", "1 h 1 min"),
        (90, "1 h 30", "1 h 30 min"),
        (120, "2 h", "2 h"),
        (1439, "23 h 59", "23 h 59 min"),
        (1440, "1 jour", "1 day"),
        (1500, "1 jour 1 h", "1 day 1 h"),
        (1559, "1 jour 1 h", "1 day 1 h"),
        (1499, "1 jour", "1 day"),
        (2880, "2 jours", "2 days"),
        (2940, "2 jours 1 h", "2 days 1 h"),
    ],
)
def test_humanize_minutes(minutes: int, french: str, english: str) -> None:
    """Durations are written in French or English, dropping a zero part."""
    assert humanize_minutes(minutes, "fr") == french
    assert humanize_minutes(minutes, "en") == english


@pytest.mark.parametrize(
    ("days", "french", "english"),
    [
        (-3, "0 jour", "0 days"),
        (0, "0 jour", "0 days"),
        (1, "1 jour", "1 day"),
        (2, "2 jours", "2 days"),
        (30, "30 jours", "30 days"),
    ],
)
def test_humanize_days(days: int, french: str, english: str) -> None:
    """A day count uses the singular only for 1 (and 0 in French)."""
    assert humanize_days(days, "fr") == french
    assert humanize_days(days, "en") == english


@pytest.mark.parametrize(
    ("lang", "word"),
    [("fr", "jour"), ("FR", "jour"), ("fr-CA", "jour"), ("en", "day"), ("en-GB", "day"), ("de", "day"), ("", "day")],
)
def test_language_detection(lang: str, word: str) -> None:
    """French is any language starting with ``fr``, whatever the case; everything else is English."""
    assert humanize_days(1, lang) == f"1 {word}"


# --- format_when and truncate ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("all_day", "lang", "expected"),
    [
        (False, "fr", "10/03/2027 09:00"),
        (False, "en", "2027-03-10 09:00"),
        (True, "fr", "10/03/2027"),
        (True, "en", "2027-03-10"),
    ],
)
def test_format_when(all_day: bool, lang: str, expected: str) -> None:
    """A date, or a date and a time, in the language of Home Assistant."""
    assert format_when(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), all_day, TZ, lang) == expected


def test_format_when_converts_to_the_time_zone() -> None:
    """An instant in UTC is shown in the time zone of Home Assistant."""
    assert format_when(datetime(2027, 7, 10, 7, 0, tzinfo=UTC), all_day=False, tz=TZ, lang="en") == "2027-07-10 09:00"


@pytest.mark.parametrize(
    ("text", "limit", "expected"),
    [
        ("", 5, ""),
        ("abc", 3, "abc"),
        ("abc", 5, "abc"),
        ("abcdef", 5, "abcd…"),
        ("abcdef", 1, "…"),
        ("abcdef", 0, ""),
        ("abcdef", -2, ""),
    ],
)
def test_truncate(text: str, limit: int, expected: str) -> None:
    """A text that fits is unchanged; a longer one ends with an ellipsis and fits the limit."""
    assert truncate(text, limit) == expected


# --- build_context ---------------------------------------------------------------------------------------------------


def test_build_context_timed_event_before_start() -> None:
    """A timed event in the future: positive ``minutes_until``, status future."""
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


def test_build_context_timed_event_ongoing_and_past() -> None:
    """After the start: ``minutes_ago`` grows, ``minutes_until`` is 0; the status follows the end."""
    event = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=TZ), datetime(2027, 3, 10, 10, 0, tzinfo=TZ))

    ongoing = build_context(event, NOW, TZ, "c", "fr")
    past = build_context(event, datetime(2027, 3, 10, 11, 0, tzinfo=TZ), TZ, "c", "fr")

    assert (ongoing["status"], ongoing["minutes_until"], ongoing["minutes_ago"], ongoing["event_date"]) == (
        "ongoing",
        "0",
        "60",
        "1 h",
    )
    assert (past["status"], past["minutes_ago"], past["event_date"]) == ("past", "180", "3 h")
    assert ongoing["event_start"] == "10/03/2027 08:00"


@pytest.mark.parametrize(
    ("now", "status"),
    [
        (datetime(2027, 3, 10, 7, 59, 59, tzinfo=TZ), "future"),
        (datetime(2027, 3, 10, 8, 0, tzinfo=TZ), "ongoing"),
        (datetime(2027, 3, 10, 8, 59, 59, tzinfo=TZ), "ongoing"),
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), "past"),
    ],
)
def test_build_context_status_boundaries(now: datetime, status: str) -> None:
    """The start is inclusive and the end exclusive."""
    event = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=TZ), datetime(2027, 3, 10, 9, 0, tzinfo=TZ))

    assert build_context(event, now, TZ, "c", "en")["status"] == status


def test_build_context_all_day_event() -> None:
    """An all-day event shows dates; ``event_end`` is the last day (inclusive); days are calendar dates."""
    event = make_event(date(2027, 3, 12), date(2027, 3, 15), "Conference", all_day=True)

    context = build_context(event, NOW, TZ, "Family", "fr")

    assert context["event_start"] == "12/03/2027"
    assert context["event_end"] == "14/03/2027"
    assert context["event_date"] == "2 jours"
    assert context["days_until"] == "2"
    assert context["status"] == "future"


def test_build_context_all_day_event_today_and_past() -> None:
    """An all-day event of today is 0 days away and ongoing; of yesterday, it is a negative number of days."""
    today = make_event(date(2027, 3, 10), all_day=True)
    yesterday = make_event(date(2027, 3, 9), all_day=True)

    today_context = build_context(today, NOW, TZ, "c", "en")
    yesterday_context = build_context(yesterday, NOW, TZ, "c", "en")

    assert (today_context["days_until"], today_context["event_date"], today_context["status"]) == (
        "0",
        "0 days",
        "ongoing",
    )
    assert (yesterday_context["days_until"], yesterday_context["event_date"], yesterday_context["status"]) == (
        "-1",
        "1 day",
        "past",
    )
    assert yesterday_context["event_end"] == "2027-03-09"


def test_build_context_days_use_the_local_date() -> None:
    """Late in the evening UTC is already tomorrow in Paris."""
    event = make_event(date(2027, 3, 11), all_day=True)
    now = datetime(2027, 3, 10, 23, 30, tzinfo=UTC)  # 00:30 on the 11th in Paris

    context = build_context(event, now, TZ, "c", "en")

    assert context["days_until"] == "0"
    assert context["status"] == "ongoing"


def test_build_context_missed_by() -> None:
    """``missed_by`` exists only when recipients are given, joined by a comma."""
    event = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=TZ))

    assert "missed_by" not in build_context(event, NOW, TZ, "c", "en")
    assert "missed_by" not in build_context(event, NOW, TZ, "c", "en", ())
    assert build_context(event, NOW, TZ, "c", "en", ["alice"])["missed_by"] == "alice"
    assert build_context(event, NOW, TZ, "c", "en", ("alice", "bob"))["missed_by"] == "alice, bob"


def test_build_context_minutes_are_rounded() -> None:
    """A partial minute is rounded to the nearest minute."""
    event = make_event(NOW + timedelta(minutes=10, seconds=40))

    context = build_context(event, NOW, TZ, "c", "en")

    assert context["minutes_until"] == "11"
    assert context["event_date"] == "11 min"


def _paris(hour: int, minute: int, *, fold: int = 0) -> datetime:
    """Return an aware datetime of the autumn change day (2026-10-25) in Paris; 02:xx happens twice."""
    return datetime(2026, 10, 25, hour, minute, tzinfo=TZ, fold=fold)


@pytest.mark.parametrize(
    ("start", "end", "now", "status", "until", "ago"),
    [
        # Same time zone throughout: the first 02:xx is 00:xx UTC, the second one 01:xx UTC.
        (_paris(2, 40, fold=1), _paris(3, 10), _paris(2, 10), "future", "90", "0"),
        (_paris(2, 10), _paris(2, 50, fold=1), _paris(2, 10, fold=1), "ongoing", "0", "60"),
        (_paris(2, 10), _paris(2, 20), _paris(2, 15, fold=1), "past", "0", "65"),
        (_paris(2, 30, fold=1), _paris(2, 50, fold=1), _paris(2, 30), "future", "60", "0"),
        (_paris(2, 10), _paris(2, 20, fold=1), _paris(2, 30), "ongoing", "0", "20"),
    ],
)
def test_build_context_across_the_autumn_fold(
    start: datetime, end: datetime, now: datetime, status: str, until: str, ago: str
) -> None:
    """The status and the minutes are exact elapsed times, even when the datetimes share a time zone."""
    context = build_context(make_event(start, end), now, TZ, "c", "en")

    assert context["status"] == status
    assert context["minutes_until"] == until
    assert context["minutes_ago"] == ago
    assert context["days_until"] == "0"


def test_build_context_event_date_across_the_autumn_fold() -> None:
    """The humanised distance to the start is an elapsed time: 90 minutes, not the 30 of the wall clock."""
    event = make_event(_paris(2, 40, fold=1), _paris(3, 10))

    assert build_context(event, _paris(2, 10), TZ, "c", "en")["event_date"] == "1 h 30 min"


def test_every_context_marker_is_a_known_marker() -> None:
    """The context holds exactly the known markers (and ``missed_by`` when asked)."""
    event = make_event(NOW)

    assert set(build_context(event, NOW, TZ, "c", "en")) == KNOWN_MARKERS
    assert set(build_context(event, NOW, TZ, "c", "en", ["a"])) == MISSED_MARKERS


# --- replaced titles (revision 17) -----------------------------------------------------------------------------------


def test_build_context_shows_the_replaced_title() -> None:
    """``event_name`` is the title after the replacements; description and location are untouched."""
    event = make_event(
        datetime(2027, 3, 10, 9, 30, tzinfo=TZ),
        summary="Bastien - anniversaire",
        description="Bastien - anniversaire at home",
        location="Bastien - anniversaire street",
    )
    titles = TitleRules.from_options([], "", [{"search": " - anniversaire", "replace": ""}])

    context = build_context(event, NOW, TZ, "Family", "en", titles=titles)

    assert context["event_name"] == "Bastien"
    assert context["event_description"] == "Bastien - anniversaire at home"
    assert context["event_location"] == "Bastien - anniversaire street"


def test_build_context_without_replacements_shows_the_summary() -> None:
    """By default, and with rules that only hide, the title is the summary."""
    event = make_event(datetime(2027, 3, 10, 9, 30, tzinfo=TZ), summary="  Dentist  x ")
    hiding = TitleRules.from_options(["poubelle"], "", [])

    assert build_context(event, NOW, TZ, "c", "en")["event_name"] == "  Dentist  x "
    assert build_context(event, NOW, TZ, "c", "en", titles=hiding)["event_name"] == "  Dentist  x "
