"""Tests of the planner: read window, steps of an event, all-day times, event status and choice of text."""

from datetime import UTC, date, datetime, time, timedelta

from custom_components.calendar_nevermiss.const import OUTAGE_LOOKBACK_CAP, EventStatus, KindMode
from custom_components.calendar_nevermiss.models import AllDayRule, ReminderRule, event_key
from custom_components.calendar_nevermiss.planner import (
    ReadWindow,
    all_day_notify_at,
    build_steps,
    choose_text,
    event_status,
    ignored_events,
    is_start_step,
    read_window,
)
from custom_components.calendar_nevermiss.titles import TitleRules
import pytest

from .helpers import CALENDAR, TZ, make_config, make_event

NOW = datetime(2027, 3, 10, 12, 0, tzinfo=TZ)
TIMED_ONLY = {"all_day_mode": KindMode.IGNORE}
ALL_DAY_ONLY = {"timed_mode": KindMode.IGNORE}
BOTH_IGNORED = {"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}
TIMED_EVENT = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ), summary="Dentist")
ALL_DAY_EVENT = make_event(date(2027, 3, 12), all_day=True, summary="Holiday")
HIDING = TitleRules.from_options(["poubelle"], "", [])
BIN_TIMED = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ), summary="Sortir les poubelles")
BIN_ALL_DAY = make_event(date(2027, 3, 12), all_day=True, summary="Poubelles jaunes")


def _paris(*args: int, fold: int = 0) -> datetime:
    """Return an aware Paris datetime, with the fold given for an ambiguous time."""
    return datetime(*args, tzinfo=TZ, fold=fold)  # type: ignore[arg-type]


# --- all_day_notify_at and is_start_step -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start_date", "days", "at", "expected"),
    [
        (date(2027, 3, 12), 0, time(8, 0), datetime(2027, 3, 12, 7, 0, tzinfo=UTC)),
        (date(2027, 3, 12), 10, time(23, 30), datetime(2027, 3, 2, 22, 30, tzinfo=UTC)),
        (date(2027, 7, 12), 0, time(8, 0), datetime(2027, 7, 12, 6, 0, tzinfo=UTC)),
        # Spring forward (2027-03-28): 02:30 does not exist and lands after the gap.
        (date(2027, 3, 28), 0, time(2, 30), datetime(2027, 3, 28, 1, 30, tzinfo=UTC)),
        # Days are calendar dates: 08:00 the day before the change is 23 hours before 08:00 the day of the change.
        (date(2027, 3, 29), 1, time(8, 0), datetime(2027, 3, 28, 6, 0, tzinfo=UTC)),
        # Autumn fold (2027-10-31): 02:30 happens twice, the first one is used, whatever the fold of the given time.
        (date(2027, 10, 31), 0, time(2, 30), datetime(2027, 10, 31, 0, 30, tzinfo=UTC)),
        (date(2027, 10, 31), 0, time(2, 30, fold=1, tzinfo=UTC), datetime(2027, 10, 31, 0, 30, tzinfo=UTC)),
    ],
    ids=[
        "winter",
        "ten_days_before",
        "summer",
        "spring_gap",
        "across_the_change",
        "autumn_fold",
        "fold_and_zone_ignored",
    ],
)
def test_all_day_notify_at(start_date: date, days: int, at: time, expected: datetime) -> None:
    """A reminder is sent at a local time, counted in calendar days, and returned in UTC."""
    assert all_day_notify_at(start_date, days, at, TZ) == expected


def test_only_the_zero_steps_are_start_steps() -> None:
    """Only ``o0`` and ``d0`` are start steps."""
    assert [is_start_step(step) for step in ("o0", "d0", "o-15", "d1", "o00", "")] == [True, True] + [False] * 4


# --- build_steps -----------------------------------------------------------------------------------------------------


def test_build_steps_timed_event() -> None:
    """A timed event gets one step per rule, due at start + offset (an instant, whatever its zone), expiring after the expiry."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))
    config = make_config(
        reminders=(ReminderRule(-15, "a"), ReminderRule(0, "b"), ReminderRule(30, "c")), expiry_minutes=45
    )

    steps = build_steps([event], config, TZ)

    assert [(step.step_id, step.is_start) for step in steps] == [("o-15", False), ("o0", True), ("o30", False)]
    assert [step.notify_at for step in steps] == [
        datetime(2027, 3, 10, 7, 45, tzinfo=UTC),
        datetime(2027, 3, 10, 8, 0, tzinfo=UTC),
        datetime(2027, 3, 10, 8, 30, tzinfo=UTC),
    ]
    assert all(step.expire_at - step.notify_at == timedelta(minutes=45) for step in steps)
    assert all(step.event_key == event_key(CALENDAR, event) and step.event is event for step in steps)
    utc = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=UTC))
    assert [s.notify_at for s in build_steps([utc], config, TZ)] == [s.notify_at for s in steps]


def test_build_steps_all_day_event() -> None:
    """An all-day event gets one step per all-day rule at the all-day time; a multi-day event uses its first day only."""
    config = make_config(all_day_reminders=(AllDayRule(2, "a"), AllDayRule(1, "b"), AllDayRule(0, "c")))

    steps = build_steps([make_event(date(2027, 3, 12), date(2027, 3, 15), all_day=True)], config, TZ)

    assert [(step.step_id, step.is_start) for step in steps] == [("d2", False), ("d1", False), ("d0", True)]
    assert [step.notify_at for step in steps] == [datetime(2027, 3, day, 7, 0, tzinfo=UTC) for day in (10, 11, 12)]


def test_build_steps_each_kind_uses_its_own_rules_and_modes() -> None:
    """Rules of the other kind never apply, an ignored kind has no step, a rule given twice gives one step, no rule gives none."""
    events = [ALL_DAY_EVENT, TIMED_EVENT]

    assert {s.step_id for s in build_steps([TIMED_EVENT], make_config(), TZ)} == {"o-15", "o0"}
    assert {s.event for s in build_steps(events, make_config(**TIMED_ONLY), TZ)} == {TIMED_EVENT}
    assert {s.event for s in build_steps(events, make_config(**ALL_DAY_ONLY), TZ)} == {ALL_DAY_EVENT}
    assert not build_steps(events, make_config(**BOTH_IGNORED), TZ)
    assert not build_steps([TIMED_EVENT], make_config(reminders=()), TZ)
    assert not build_steps([], make_config(), TZ)
    twice = make_config(
        reminders=(ReminderRule(0, "a"), ReminderRule(0, "b")),
        all_day_reminders=(AllDayRule(0, "a"), AllDayRule(0, "b")),
    )
    assert [s.step_id for s in build_steps(events, twice, TZ)] == ["d0", "o0"]


@pytest.mark.parametrize(
    ("event", "reminders", "expected"),
    [
        # One hour before 03:30 CEST is 01:30 CET: offsets are real durations, not wall-clock differences.
        (_paris(2027, 3, 28, 3, 30), -60, datetime(2027, 3, 28, 0, 30, tzinfo=UTC)),
        # The two 02:30 of the autumn fold are two different instants, an hour apart.
        (_paris(2027, 10, 31, 2, 30), -60, datetime(2027, 10, 30, 23, 30, tzinfo=UTC)),
        (_paris(2027, 10, 31, 2, 30, fold=1), -60, datetime(2027, 10, 31, 0, 30, tzinfo=UTC)),
    ],
    ids=["spring_gap", "fold_first", "fold_second"],
)
def test_build_steps_timed_event_across_a_time_change(event: datetime, reminders: int, expected: datetime) -> None:
    """The step of a timed event is an exact elapsed time before the start."""
    steps = build_steps([make_event(event)], make_config(reminders=(ReminderRule(reminders, "x"),)), TZ)

    assert steps[0].notify_at == expected


def test_build_steps_gives_no_step_to_a_hidden_event_of_either_kind() -> None:
    """Hidden events (by words or by pattern) are planned for nobody; the others keep their steps; a replacement does not hide."""
    steps = build_steps([BIN_TIMED, TIMED_EVENT, BIN_ALL_DAY, ALL_DAY_EVENT], make_config(titles=HIDING), TZ)
    by_pattern = build_steps(
        [BIN_TIMED, TIMED_EVENT], make_config(titles=TitleRules.from_options([], "^sortir", [])), TZ
    )
    replaced = build_steps(
        [TIMED_EVENT], make_config(titles=TitleRules.from_options([], "", [{"search": "Dentist", "replace": "D"}])), TZ
    )

    assert {step.event for step in steps} == {TIMED_EVENT, ALL_DAY_EVENT}
    assert {step.event for step in by_pattern} == {TIMED_EVENT}
    assert {step.event.summary for step in replaced} == {"Dentist"}


# --- ignored_events --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"timed_mode": KindMode.IGNORE, "timed_ignored_log": True}, [TIMED_EVENT]),
        ({"all_day_mode": KindMode.IGNORE, "all_day_ignored_log": True}, [ALL_DAY_EVENT]),
        ({**BOTH_IGNORED, "timed_ignored_log": True, "all_day_ignored_log": True}, [TIMED_EVENT, ALL_DAY_EVENT]),
        # The log flag of a kind only counts when that kind is ignored, and an ignored kind is not logged without it.
        ({"timed_ignored_log": True, "all_day_ignored_log": True}, []),
        ({**BOTH_IGNORED, "all_day_ignored_log": True}, [ALL_DAY_EVENT]),
        ({"timed_mode": KindMode.IGNORE}, []),
    ],
    ids=["timed", "all_day", "both", "flags_without_ignore", "one_flag", "ignored_not_logged"],
)
def test_ignored_events_picks_the_events_of_an_ignored_logged_kind(changes: dict[str, object], expected: list) -> None:
    """An event is picked when its kind is ignored and the log flag of that kind is on, in the order given."""
    seen: set[str] = set()

    picked = ignored_events([TIMED_EVENT, ALL_DAY_EVENT], make_config(**changes), seen)

    assert picked == expected
    assert seen == {event_key(CALENDAR, event) for event in expected}


def test_ignored_events_once_per_key_and_never_a_hidden_event() -> None:
    """An event is picked once per key; a flag off does not mark it seen; hidden events are never picked."""
    config = make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True)
    other = make_event(datetime(2027, 3, 12, 14, 0, tzinfo=TZ), summary="Lunch")
    seen: set[str] = set()

    assert not ignored_events([TIMED_EVENT], make_config(timed_mode=KindMode.IGNORE), seen)
    assert not seen
    assert ignored_events([TIMED_EVENT, TIMED_EVENT], config, seen) == [TIMED_EVENT]
    assert ignored_events([TIMED_EVENT, other], config, seen) == [other]
    hiding = make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True, titles=HIDING)
    assert not ignored_events([BIN_TIMED], hiding, set())


# --- read_window -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("reminders", "expiry", "start_back", "end_ahead"),
    [
        ((-15, 0), 30, timedelta(minutes=30), timedelta(minutes=16)),
        ((-10080, 120), 30, timedelta(minutes=150), timedelta(days=7, minutes=1)),
        ((10,), 30, timedelta(minutes=40), timedelta(minutes=1)),
        ((), 150, timedelta(minutes=150), timedelta(minutes=1)),
    ],
    ids=["lead_and_start", "long_lead_and_late_reminder", "positive_only", "no_rule_long_expiry"],
)
def test_read_window_of_timed_events(
    reminders: tuple[int, ...], expiry: int, start_back: timedelta, end_ahead: timedelta
) -> None:
    """The window looks ahead by the largest lead plus a minute and back by the expiry plus the latest delay."""
    config = make_config(reminders=tuple(ReminderRule(o, "x") for o in reminders), expiry_minutes=expiry, **TIMED_ONLY)

    window = read_window(config, NOW, None, TZ)

    assert (window.start, window.end) == (NOW - start_back, NOW + end_ahead)


def test_read_window_of_all_day_events() -> None:
    """All-day events extend the window to local midnights; a 7-day lead and a long expiry widen it."""
    default = read_window(make_config(), NOW, None, TZ)
    far = read_window(
        make_config(expiry_minutes=4320, all_day_reminders=(AllDayRule(7, "x"), AllDayRule(0, "y"))), NOW, None, TZ
    )
    timed_ignored = read_window(make_config(reminders=(ReminderRule(-10080, "x"),), **ALL_DAY_ONLY), NOW, None, TZ)

    assert default.end == datetime(2027, 3, 12, 0, 0, tzinfo=TZ)
    assert default.start == datetime(2027, 3, 9, 0, 0, tzinfo=TZ) - timedelta(minutes=30)
    assert far.covers(make_event(date(2027, 3, 8), all_day=True))
    assert far.end == datetime(2027, 3, 18, 0, 0, tzinfo=TZ)
    assert timed_ignored.end == datetime(2027, 3, 12, 0, 0, tzinfo=TZ)


def test_read_window_without_any_reminder_to_read() -> None:
    """With both kinds ignored, or timed ignored and no all-day rule, the window is the last expiry period and the next minute."""
    plain = ReadWindow(start=NOW - timedelta(minutes=30), end=NOW + timedelta(minutes=1))
    late = (ReminderRule(-10080, "x"), ReminderRule(120, "y"))

    assert read_window(make_config(**BOTH_IGNORED), NOW, None, TZ) == plain
    assert read_window(make_config(reminders=late, all_day_reminders=(), **ALL_DAY_ONLY), NOW, None, TZ) == plain
    assert read_window(make_config(all_day_reminders=(), reminders=()), NOW, None, TZ) == plain


def test_read_window_all_day_only_widens_a_timed_window() -> None:
    """The all-day bounds never shrink the far end of the timed lead."""
    config = make_config(reminders=(ReminderRule(-10080, "x"), ReminderRule(0, "y")), expiry_minutes=6000)

    window = read_window(config, NOW, None, TZ)

    assert window.end == NOW.astimezone(UTC) + timedelta(days=7, minutes=1)
    assert window.start == datetime(2027, 3, 9, 0, 0, tzinfo=TZ).astimezone(UTC) - timedelta(hours=100)


def test_read_window_after_an_outage_goes_back_to_the_last_scan_within_the_cap() -> None:
    """The window goes back to the last scan minus the expiry and the latest delay, at most 7 days."""
    normal = read_window(make_config(**TIMED_ONLY), NOW, None, TZ)
    late = make_config(reminders=(ReminderRule(0, "x"), ReminderRule(45, "y")), **TIMED_ONLY)
    inside = NOW - timedelta(days=7) + timedelta(hours=1)

    assert read_window(make_config(**TIMED_ONLY), NOW, NOW - timedelta(days=2), TZ).start == NOW - timedelta(
        days=2, minutes=30
    )
    assert read_window(late, NOW, NOW - timedelta(hours=5), TZ).start == NOW - timedelta(hours=5, minutes=75)
    assert read_window(make_config(**TIMED_ONLY), NOW, inside, TZ).start == inside - timedelta(minutes=30)
    assert read_window(make_config(**TIMED_ONLY), NOW, NOW - timedelta(days=20), TZ).start == NOW - OUTAGE_LOOKBACK_CAP
    for recent in (timedelta(minutes=-1), timedelta(minutes=-30), timedelta(0)):
        assert read_window(make_config(**TIMED_ONLY), NOW, NOW + recent, TZ) == normal


@pytest.mark.parametrize(
    ("now", "reminder", "expiry_minutes", "last_scan", "start", "end"),
    [
        # Spring forward (2027-03-28): the day has 23 hours.
        (
            _paris(2027, 3, 27, 12, 0),
            -1440,
            30,
            None,
            datetime(2027, 3, 27, 10, 30, tzinfo=UTC),
            datetime(2027, 3, 28, 11, 1, tzinfo=UTC),
        ),
        # Autumn fall-back (2026-10-25): the day has 25 hours.
        (
            _paris(2026, 10, 25, 12, 0),
            -15,
            1440,
            None,
            datetime(2026, 10, 24, 11, 0, tzinfo=UTC),
            datetime(2026, 10, 25, 11, 16, tzinfo=UTC),
        ),
        # An older scan is capped at exactly 7 days of elapsed time, not 7 days of wall-clock.
        (
            _paris(2026, 10, 28, 12, 0),
            -15,
            30,
            _paris(2026, 10, 1, 12, 0),
            datetime(2026, 10, 21, 11, 0, tzinfo=UTC),
            datetime(2026, 10, 28, 11, 16, tzinfo=UTC),
        ),
    ],
    ids=["spring_forward", "fall_back", "capped_outage"],
)
def test_read_window_across_a_time_change(
    now: datetime, reminder: int, expiry_minutes: int, last_scan: datetime | None, start: datetime, end: datetime
) -> None:
    """The window is exact elapsed time across a time change, and its bounds are in UTC."""
    config = make_config(reminders=(ReminderRule(reminder, "x"),), expiry_minutes=expiry_minutes, **TIMED_ONLY)

    window = read_window(config, now, last_scan, TZ)

    assert (window.start, window.end) == (start, end)
    assert window.start.utcoffset() == window.end.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("now", "start", "end"),
    [
        (
            _paris(2027, 3, 28, 12, 0),
            datetime(2027, 3, 26, 22, 30, tzinfo=UTC),
            datetime(2027, 3, 29, 22, 0, tzinfo=UTC),
        ),
        (
            _paris(2026, 10, 25, 12, 0),
            datetime(2026, 10, 23, 21, 30, tzinfo=UTC),
            datetime(2026, 10, 26, 23, 0, tzinfo=UTC),
        ),
    ],
    ids=["spring_forward", "fall_back"],
)
def test_read_window_all_day_bounds_are_local_midnights_on_a_time_change_day(
    now: datetime, start: datetime, end: datetime
) -> None:
    """The all-day bounds are the local midnights, as exact UTC instants, on a 23 or 25-hour day."""
    window = read_window(make_config(), now, None, TZ)

    assert (window.start, window.end) == (start, end)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (datetime(2027, 3, 10, 11, 0, tzinfo=TZ), datetime(2027, 3, 10, 11, 30, tzinfo=TZ), False),
        (datetime(2027, 3, 10, 11, 0, tzinfo=TZ), datetime(2027, 3, 10, 11, 30, 1, tzinfo=TZ), True),
        (datetime(2027, 3, 10, 12, 15, 59, tzinfo=TZ), datetime(2027, 3, 10, 13, 0, tzinfo=TZ), True),
        (datetime(2027, 3, 10, 12, 16, tzinfo=TZ), datetime(2027, 3, 10, 13, 0, tzinfo=TZ), False),
        (datetime(2027, 3, 1, tzinfo=TZ), datetime(2027, 3, 30, tzinfo=TZ), True),
    ],
    ids=[
        "ends_at_the_start",
        "ends_a_second_later",
        "starts_just_before_the_end",
        "starts_at_the_end",
        "spans_the_window",
    ],
)
def test_read_window_covers(start: datetime, end: datetime, expected: bool) -> None:
    """An event is covered when it ends after the window start and starts before the window end (both exclusive)."""
    window = ReadWindow(start=datetime(2027, 3, 10, 11, 30, tzinfo=TZ), end=datetime(2027, 3, 10, 12, 16, tzinfo=TZ))

    assert window.covers(make_event(start, end)) is expected


def test_read_window_covers_and_event_status_compare_instants_across_the_autumn_fold() -> None:
    """Datetimes sharing a time zone are compared as instants, not wall-clock times, whatever their fold."""
    window = ReadWindow(start=_paris(2026, 10, 25, 2, 10, fold=1), end=_paris(2026, 10, 25, 2, 50, fold=1))
    over_before = make_event(_paris(2026, 10, 25, 2, 30), _paris(2026, 10, 25, 2, 40))
    overlapping = make_event(_paris(2026, 10, 25, 2, 5), _paris(2026, 10, 25, 2, 45, fold=1))
    event = make_event(_paris(2026, 10, 25, 2, 10), _paris(2026, 10, 25, 2, 20, fold=1))

    assert window.covers(over_before) is False
    assert window.covers(overlapping) is True
    assert event_status(event, _paris(2026, 10, 25, 2, 15, fold=1)) == EventStatus.ONGOING
    assert event_status(event, _paris(2026, 10, 25, 2, 20, fold=1)) == EventStatus.PAST
    assert (
        event_status(
            make_event(_paris(2026, 10, 25, 2, 10, fold=1), _paris(2026, 10, 25, 2, 40, fold=1)),
            _paris(2026, 10, 25, 2, 30),
        )
        == EventStatus.FUTURE
    )


# --- event_status and choose_text ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2027, 3, 10, 8, 59, 59, tzinfo=TZ), EventStatus.FUTURE),
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 10, 9, 59, 59, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 10, 10, 0, tzinfo=TZ), EventStatus.PAST),
    ],
)
def test_event_status_timed(now: datetime, expected: EventStatus) -> None:
    """The start is inclusive, the end exclusive."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), datetime(2027, 3, 10, 10, 0, tzinfo=TZ))

    assert event_status(event, now) == expected


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2027, 3, 11, 23, 59, 59, tzinfo=TZ), EventStatus.FUTURE),
        (datetime(2027, 3, 12, 0, 0, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 12, 23, 59, 59, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 13, 0, 0, tzinfo=TZ), EventStatus.PAST),
    ],
)
def test_event_status_all_day_exclusive_end(now: datetime, expected: EventStatus) -> None:
    """The end of an all-day event is the local midnight after its last day, exclusive."""
    assert event_status(ALL_DAY_EVENT, now) == expected


LATE_CONFIG = make_config(reminders=(ReminderRule(-15, "before"), ReminderRule(0, "start"), ReminderRule(30, "after")))


@pytest.mark.parametrize(
    ("step_id", "status", "expected"),
    [
        ("o-15", EventStatus.FUTURE, "before"),
        ("d1", EventStatus.FUTURE, "tomorrow"),
        ("o-15", EventStatus.ONGOING, "ongoing"),
        ("d1", EventStatus.ONGOING, "ongoing"),
        ("o0", EventStatus.ONGOING, "start"),
        ("o30", EventStatus.ONGOING, "after"),
        ("d0", EventStatus.ONGOING, "today"),
        ("o-15", EventStatus.PAST, "past"),
        ("o0", EventStatus.PAST, "past"),
        ("d0", EventStatus.PAST, "past"),
        ("o99", EventStatus.PAST, "past"),
        ("o99", EventStatus.FUTURE, ""),
        ("d9", EventStatus.ONGOING, "ongoing"),
        ("", EventStatus.ONGOING, ""),
        ("z5", EventStatus.FUTURE, ""),
    ],
)
def test_choose_text(step_id: str, status: EventStatus, expected: str) -> None:
    """The text is the rule's, the ongoing text for an early reminder after the start, the past text after the end."""
    assert choose_text(step_id, status, LATE_CONFIG) == expected
