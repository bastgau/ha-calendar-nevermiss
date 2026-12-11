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


# --- all_day_notify_at -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start_date", "days", "at", "expected"),
    [
        (date(2027, 3, 12), 0, time(8, 0), datetime(2027, 3, 12, 7, 0, tzinfo=UTC)),
        (date(2027, 3, 12), 1, time(8, 0), datetime(2027, 3, 11, 7, 0, tzinfo=UTC)),
        (date(2027, 3, 12), 10, time(23, 30), datetime(2027, 3, 2, 22, 30, tzinfo=UTC)),
        (date(2027, 7, 12), 0, time(8, 0), datetime(2027, 7, 12, 6, 0, tzinfo=UTC)),
        # Spring forward (2027-03-28): 02:30 does not exist and lands after the gap.
        (date(2027, 3, 28), 0, time(2, 30), datetime(2027, 3, 28, 1, 30, tzinfo=UTC)),
        # Days are calendar dates: 08:00 the day before the change is 23 hours before 08:00 the day of the change.
        (date(2027, 3, 29), 1, time(8, 0), datetime(2027, 3, 28, 6, 0, tzinfo=UTC)),
        (date(2027, 3, 29), 2, time(8, 0), datetime(2027, 3, 27, 7, 0, tzinfo=UTC)),
        # Autumn fold (2027-10-31): 02:30 happens twice, the first one is used.
        (date(2027, 10, 31), 0, time(2, 30), datetime(2027, 10, 31, 0, 30, tzinfo=UTC)),
        (date(2027, 10, 31), 0, time(8, 0), datetime(2027, 10, 31, 7, 0, tzinfo=UTC)),
        (date(2027, 11, 1), 1, time(8, 0), datetime(2027, 10, 31, 7, 0, tzinfo=UTC)),
        (date(2027, 10, 31), 1, time(8, 0), datetime(2027, 10, 30, 6, 0, tzinfo=UTC)),
    ],
)
def test_all_day_notify_at(start_date: date, days: int, at: time, expected: datetime) -> None:
    """A reminder is sent at a local time, counted in calendar days, and returned in UTC."""
    result = all_day_notify_at(start_date, days, at, TZ)

    assert result == expected
    assert result.utcoffset() == timedelta(0)


def test_all_day_notify_at_ignores_fold_and_timezone_of_the_time() -> None:
    """The time of day is a naive local time: its fold and time zone are not used."""
    expected = datetime(2027, 10, 31, 0, 30, tzinfo=UTC)

    assert all_day_notify_at(date(2027, 10, 31), 0, time(2, 30, fold=1), TZ) == expected
    assert all_day_notify_at(date(2027, 10, 31), 0, time(2, 30, tzinfo=UTC), TZ) == expected


# --- is_start_step ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("step_id", "expected"),
    [("o0", True), ("d0", True), ("o-15", False), ("o30", False), ("d1", False), ("o00", False), ("", False)],
)
def test_is_start_step(step_id: str, expected: bool) -> None:
    """Only ``o0`` and ``d0`` are start steps."""
    assert is_start_step(step_id) is expected


# --- build_steps: timed events ---------------------------------------------------------------------------------------


def test_build_steps_timed_event() -> None:
    """A timed event gets one step per rule, due at start + offset, expiring after the expiry."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))
    config = make_config(reminders=(ReminderRule(-15, "a"), ReminderRule(0, "b"), ReminderRule(30, "c")))

    steps = build_steps([event], config, TZ)

    key = event_key(CALENDAR, event)
    assert [(step.step_id, step.is_start) for step in steps] == [("o-15", False), ("o0", True), ("o30", False)]
    assert [step.notify_at for step in steps] == [
        datetime(2027, 3, 10, 7, 45, tzinfo=UTC),
        datetime(2027, 3, 10, 8, 0, tzinfo=UTC),
        datetime(2027, 3, 10, 8, 30, tzinfo=UTC),
    ]
    assert all(step.expire_at - step.notify_at == timedelta(minutes=30) for step in steps)
    assert all(step.event_key == key and step.event is event for step in steps)


@pytest.mark.parametrize("minutes", [30, 150, 6, 10080])
def test_build_steps_expiry(minutes: int) -> None:
    """A step expires ``expiry_minutes`` after it is due."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))

    steps = build_steps([event], make_config(expiry_minutes=minutes), TZ)

    assert all(step.expire_at - step.notify_at == timedelta(minutes=minutes) for step in steps)


def test_build_steps_timed_event_ignores_all_day_rules() -> None:
    """The all-day rules never produce a step of a timed event."""
    event = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))

    steps = build_steps([event], make_config(), TZ)

    assert {step.step_id for step in steps} == {"o-15", "o0"}


def test_build_steps_timed_event_in_another_time_zone() -> None:
    """The start is used as an instant, whatever its time zone."""
    paris = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ))
    utc = make_event(datetime(2027, 3, 10, 8, 0, tzinfo=UTC))

    assert [step.notify_at for step in build_steps([paris], make_config(), TZ)] == [
        step.notify_at for step in build_steps([utc], make_config(), TZ)
    ]


def test_build_steps_no_rule_no_step() -> None:
    """Without timed rules a timed event has no step."""
    assert not build_steps([make_event(NOW)], make_config(reminders=()), TZ)


def test_build_steps_no_events() -> None:
    """No event, no step."""
    assert not build_steps([], make_config(), TZ)


def test_build_steps_keeps_the_event_order_and_keys_differ() -> None:
    """Steps are grouped by event in the order given; each event has its own key."""
    first = make_event(datetime(2027, 3, 10, 15, 0, tzinfo=TZ), summary="late")
    second = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="early")

    steps = build_steps([first, second], make_config(reminders=(ReminderRule(0, "x"),)), TZ)

    assert [step.event.summary for step in steps] == ["late", "early"]
    assert steps[0].event_key != steps[1].event_key


def test_build_steps_duplicate_rules_give_one_step() -> None:
    """Two rules with the same step id give one step, the first."""
    config = make_config(reminders=(ReminderRule(0, "a"), ReminderRule(0, "b")))

    steps = build_steps([make_event(NOW)], config, TZ)

    assert [step.step_id for step in steps] == ["o0"]


def test_build_steps_duplicate_all_day_rules_give_one_step() -> None:
    """Two all-day rules with the same days give one step."""
    config = make_config(all_day_reminders=(AllDayRule(0, "a"), AllDayRule(0, "b")))

    steps = build_steps([make_event(date(2027, 3, 12), all_day=True)], config, TZ)

    assert [step.step_id for step in steps] == ["d0"]


# --- build_steps: all-day events -------------------------------------------------------------------------------------


def test_build_steps_all_day_event() -> None:
    """An all-day event gets one step per all-day rule, sent at the all-day time of its day."""
    event = make_event(date(2027, 3, 12), all_day=True)
    config = make_config(all_day_reminders=(AllDayRule(2, "a"), AllDayRule(1, "b"), AllDayRule(0, "c")))

    steps = build_steps([event], config, TZ)

    assert [(step.step_id, step.is_start) for step in steps] == [("d2", False), ("d1", False), ("d0", True)]
    assert [step.notify_at for step in steps] == [
        datetime(2027, 3, 10, 7, 0, tzinfo=UTC),
        datetime(2027, 3, 11, 7, 0, tzinfo=UTC),
        datetime(2027, 3, 12, 7, 0, tzinfo=UTC),
    ]
    assert all(step.expire_at - step.notify_at == timedelta(minutes=30) for step in steps)


def test_build_steps_multi_day_event_uses_the_first_day_only() -> None:
    """A three-day event has its reminders around its first day, and ``d0`` once."""
    event = make_event(date(2027, 3, 15), date(2027, 3, 18), all_day=True)

    steps = build_steps([event], make_config(), TZ)

    assert [step.step_id for step in steps] == ["d1", "d0"]
    assert steps[1].notify_at == datetime(2027, 3, 15, 7, 0, tzinfo=UTC)


def test_build_steps_all_day_event_ignored() -> None:
    """In ``ignore`` mode all-day events have no step, timed ones are still planned."""
    all_day = make_event(date(2027, 3, 12), all_day=True)
    timed = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ))

    steps = build_steps([all_day, timed], make_config(**TIMED_ONLY), TZ)

    assert {step.event for step in steps} == {timed}


def test_build_steps_timed_event_ignored() -> None:
    """In ``ignore`` mode timed events have no step, all-day ones are still planned."""
    all_day = make_event(date(2027, 3, 12), all_day=True)
    timed = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ))

    steps = build_steps([all_day, timed], make_config(**ALL_DAY_ONLY), TZ)

    assert {step.event for step in steps} == {all_day}
    assert [step.step_id for step in steps] == ["d1", "d0"]


def test_build_steps_both_kinds_ignored() -> None:
    """With both kinds ignored no event has a step."""
    events = [make_event(date(2027, 3, 12), all_day=True), make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ))]
    config = make_config(timed_mode=KindMode.IGNORE, all_day_mode=KindMode.IGNORE)

    assert not build_steps(events, config, TZ)


def test_build_steps_all_day_event_on_dst_days() -> None:
    """The all-day time on the day of the spring change, or in the autumn fold, is the one the local clock shows first."""
    spring = make_event(date(2027, 3, 28), all_day=True)
    autumn = make_event(date(2027, 10, 31), all_day=True)
    config = make_config(all_day_time=time(2, 30), all_day_reminders=(AllDayRule(0, "x"),))

    spring_step, autumn_step = (build_steps([event], config, TZ)[0] for event in (spring, autumn))

    assert spring_step.notify_at == datetime(2027, 3, 28, 1, 30, tzinfo=UTC)
    assert autumn_step.notify_at == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)


def test_build_steps_timed_event_across_the_spring_gap() -> None:
    """Offsets are real durations: one hour before 03:30 CEST is 01:30 CET, not the non-existent 02:30."""
    event = make_event(datetime(2027, 3, 28, 3, 30, tzinfo=TZ))

    steps = build_steps([event], make_config(reminders=(ReminderRule(-60, "x"), ReminderRule(0, "y"))), TZ)

    assert steps[0].notify_at == datetime(2027, 3, 28, 0, 30, tzinfo=UTC)
    assert steps[0].notify_at.astimezone(TZ) == datetime(2027, 3, 28, 1, 30, tzinfo=TZ)
    assert steps[1].notify_at == datetime(2027, 3, 28, 1, 30, tzinfo=UTC)


def test_build_steps_timed_event_in_the_autumn_fold() -> None:
    """The two 02:30 of the autumn fold are two different instants, an hour apart."""
    first = make_event(datetime(2027, 10, 31, 2, 30, tzinfo=TZ))
    second = make_event(datetime(2027, 10, 31, 2, 30, fold=1, tzinfo=TZ))
    config = make_config(reminders=(ReminderRule(-60, "x"),))

    first_step = build_steps([first], config, TZ)[0]
    second_step = build_steps([second], config, TZ)[0]

    assert first_step.notify_at == datetime(2027, 10, 30, 23, 30, tzinfo=UTC)
    assert second_step.notify_at == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)


# --- ignored_events --------------------------------------------------------------------------------------------------

TIMED_EVENT = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ), summary="Dentist")
ALL_DAY_EVENT = make_event(date(2027, 3, 12), all_day=True, summary="Holiday")


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"timed_mode": KindMode.IGNORE, "timed_ignored_log": True}, [TIMED_EVENT]),
        ({"all_day_mode": KindMode.IGNORE, "all_day_ignored_log": True}, [ALL_DAY_EVENT]),
        (
            {
                "timed_mode": KindMode.IGNORE,
                "timed_ignored_log": True,
                "all_day_mode": KindMode.IGNORE,
                "all_day_ignored_log": True,
            },
            [TIMED_EVENT, ALL_DAY_EVENT],
        ),
        # The log flag of a kind only counts when that kind is ignored.
        ({"timed_ignored_log": True, "all_day_ignored_log": True}, []),
        # Ignored but not logged.
        ({"timed_mode": KindMode.IGNORE, "all_day_mode": KindMode.IGNORE}, []),
        ({"timed_mode": KindMode.IGNORE, "all_day_ignored_log": True}, []),
        ({"all_day_mode": KindMode.IGNORE, "timed_ignored_log": True}, []),
        ({"timed_mode": KindMode.IGNORE}, []),
        ({}, []),
    ],
)
def test_ignored_events_picks_the_events_of_an_ignored_logged_kind(changes: dict[str, object], expected: list) -> None:
    """An event is picked when its kind is ignored and the log flag of that kind is on, in the order given."""
    seen: set[str] = set()

    picked = ignored_events([TIMED_EVENT, ALL_DAY_EVENT], make_config(**changes), seen)

    assert picked == expected
    assert seen == {event_key(CALENDAR, event) for event in expected}


def test_ignored_events_once_per_key() -> None:
    """A second call with the same ``seen`` set picks nothing for an event already picked."""
    config = make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True)
    seen: set[str] = set()

    first = ignored_events([TIMED_EVENT], config, seen)
    second = ignored_events([TIMED_EVENT], config, seen)

    assert first == [TIMED_EVENT]
    assert not second


def test_ignored_events_once_per_key_within_one_call() -> None:
    """The same event twice in one read is picked once."""
    config = make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True)

    assert ignored_events([TIMED_EVENT, TIMED_EVENT], config, set()) == [TIMED_EVENT]


def test_ignored_events_new_event_is_picked_next_time() -> None:
    """Another event (another key) is picked even when the first one is already seen."""
    config = make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True)
    other = make_event(datetime(2027, 3, 12, 14, 0, tzinfo=TZ), summary="Lunch")
    seen: set[str] = set()
    ignored_events([TIMED_EVENT], config, seen)

    assert ignored_events([TIMED_EVENT, other], config, seen) == [other]
    assert len(seen) == 2


def test_ignored_events_a_kind_is_logged_once_per_key_and_kind() -> None:
    """A timed and an all-day event with the same title have different keys: both are picked."""
    timed = make_event(datetime(2027, 3, 12, 0, 0, tzinfo=TZ), summary="Same")
    all_day = make_event(date(2027, 3, 12), all_day=True, summary="Same")
    config = make_config(
        timed_mode=KindMode.IGNORE, timed_ignored_log=True, all_day_mode=KindMode.IGNORE, all_day_ignored_log=True
    )

    assert ignored_events([timed, all_day], config, set()) == [timed, all_day]


def test_ignored_events_the_flag_off_does_not_mark_the_event_as_seen() -> None:
    """An event of a kind whose flag is off is not recorded, so turning the flag on later logs it."""
    seen: set[str] = set()

    assert not ignored_events([TIMED_EVENT], make_config(timed_mode=KindMode.IGNORE), seen)
    assert not seen
    assert ignored_events([TIMED_EVENT], make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True), seen) == [
        TIMED_EVENT
    ]


def test_ignored_events_no_event() -> None:
    """No event, nothing to pick."""
    assert not ignored_events([], make_config(timed_mode=KindMode.IGNORE, timed_ignored_log=True), set())


# --- read_window -----------------------------------------------------------------------------------------------------


def test_read_window_with_negative_offsets() -> None:
    """The window looks ahead by the largest lead (plus a minute) and back by the expiry."""
    window = read_window(make_config(**TIMED_ONLY), NOW, None, TZ)

    assert window.end == NOW + timedelta(minutes=16)
    assert window.start == NOW - timedelta(minutes=30)


def test_read_window_with_a_long_lead_and_a_late_reminder() -> None:
    """A 7-day lead and a reminder after the start widen both sides."""
    config = make_config(reminders=(ReminderRule(-10080, "x"), ReminderRule(120, "y")), **TIMED_ONLY)

    window = read_window(config, NOW, None, TZ)

    assert window.end == NOW.astimezone(UTC) + timedelta(days=7, minutes=1)
    assert window.start == NOW.astimezone(UTC) - timedelta(minutes=150)


def test_read_window_positive_offsets_only() -> None:
    """Without a lead the window looks ahead by one minute only."""
    config = make_config(reminders=(ReminderRule(10, "x"),), **TIMED_ONLY)

    window = read_window(config, NOW, None, TZ)

    assert window.end == NOW + timedelta(minutes=1)
    assert window.start == NOW - timedelta(minutes=40)


def test_read_window_without_rules() -> None:
    """Without any reminder the window is only the last expiry period."""
    window = read_window(make_config(reminders=(), **TIMED_ONLY), NOW, None, TZ)

    assert window == ReadWindow(start=NOW - timedelta(minutes=30), end=NOW + timedelta(minutes=1))


def test_read_window_expiry_widens_the_past() -> None:
    """A longer expiry moves the start of the window back."""
    window = read_window(make_config(expiry_minutes=150, **TIMED_ONLY), NOW, None, TZ)

    assert window.start == NOW - timedelta(minutes=150)


def test_read_window_with_all_day_reminders() -> None:
    """All-day events extend the window to local midnights: the day after the earliest reminder, and yesterday."""
    window = read_window(make_config(), NOW, None, TZ)

    assert window.end == datetime(2027, 3, 12, 0, 0, tzinfo=TZ)
    assert window.start == datetime(2027, 3, 9, 0, 0, tzinfo=TZ) - timedelta(minutes=30)


def test_read_window_all_day_far_lead_and_long_expiry() -> None:
    """A ``d0`` of two days ago is still due with a 72 hour expiry, so its event is read."""
    config = make_config(expiry_minutes=4320, all_day_reminders=(AllDayRule(7, "x"), AllDayRule(0, "y")))
    window = read_window(config, NOW, None, TZ)
    two_days_ago = make_event(date(2027, 3, 8), all_day=True)
    in_seven_days = make_event(date(2027, 3, 17), all_day=True)

    assert window.covers(two_days_ago)
    assert window.covers(in_seven_days)
    assert window.end == datetime(2027, 3, 18, 0, 0, tzinfo=TZ)


def test_read_window_all_day_ignored_or_without_rules() -> None:
    """All-day settings are not used when all-day events are ignored or have no rule."""
    expected = read_window(make_config(**TIMED_ONLY), NOW, None, TZ)

    assert read_window(make_config(all_day_reminders=(), all_day_mode=KindMode.NOTIFY), NOW, None, TZ) == expected


def test_read_window_timed_ignored_does_not_use_the_offsets() -> None:
    """The reminders of ignored timed events widen neither side of the window."""
    config = make_config(
        reminders=(ReminderRule(-10080, "x"), ReminderRule(120, "y")),
        all_day_reminders=(),
        **ALL_DAY_ONLY,
    )

    window = read_window(config, NOW, None, TZ)

    assert window == ReadWindow(start=NOW - timedelta(minutes=30), end=NOW + timedelta(minutes=1))


def test_read_window_timed_ignored_keeps_the_all_day_bounds() -> None:
    """With timed events ignored the window is the one of the all-day reminders alone."""
    config = make_config(reminders=(ReminderRule(-10080, "x"), ReminderRule(0, "y")), **ALL_DAY_ONLY)

    window = read_window(config, NOW, None, TZ)

    assert window.end == datetime(2027, 3, 12, 0, 0, tzinfo=TZ)
    assert window.start == datetime(2027, 3, 9, 0, 0, tzinfo=TZ) - timedelta(minutes=30)


def test_read_window_timed_ignored_outage_ignores_the_late_reminders() -> None:
    """After an outage a late reminder of ignored timed events does not move the start back."""
    config = make_config(reminders=(ReminderRule(0, "x"), ReminderRule(45, "y")), all_day_reminders=(), **ALL_DAY_ONLY)
    last_scan = NOW - timedelta(hours=5)

    window = read_window(config, NOW, last_scan, TZ)

    assert window.start == last_scan - timedelta(minutes=30)


def test_read_window_both_kinds_ignored() -> None:
    """With both kinds ignored the window is the last expiry period and the next minute."""
    config = make_config(timed_mode=KindMode.IGNORE, all_day_mode=KindMode.IGNORE)

    assert read_window(config, NOW, None, TZ) == ReadWindow(
        start=NOW - timedelta(minutes=30), end=NOW + timedelta(minutes=1)
    )


def test_read_window_all_day_does_not_shrink_a_wide_timed_window() -> None:
    """The all-day bounds only widen the window: the far end of the timed lead is kept."""
    config = make_config(reminders=(ReminderRule(-10080, "x"), ReminderRule(0, "y")), expiry_minutes=6000)

    window = read_window(config, NOW, None, TZ)

    assert window.end == NOW.astimezone(UTC) + timedelta(days=7, minutes=1)
    assert window.start == datetime(2027, 3, 9, 0, 0, tzinfo=TZ).astimezone(UTC) - timedelta(hours=100)


def test_read_window_after_an_outage_extends_back_to_the_last_scan() -> None:
    """The window goes back to the last successful scan, minus the expiry."""
    last_scan = NOW - timedelta(days=2)

    window = read_window(make_config(**TIMED_ONLY), NOW, last_scan, TZ)

    assert window.start == last_scan - timedelta(minutes=30)
    assert window.end == NOW + timedelta(minutes=16)


def test_read_window_outage_extension_accounts_for_late_reminders() -> None:
    """After an outage, a reminder after the start moves the window start back by that delay too."""
    config = make_config(reminders=(ReminderRule(0, "x"), ReminderRule(45, "y")), **TIMED_ONLY)
    last_scan = NOW - timedelta(hours=5)

    window = read_window(config, NOW, last_scan, TZ)

    assert window.start == last_scan - timedelta(minutes=30) - timedelta(minutes=45)


def test_read_window_outage_extension_is_capped_at_seven_days() -> None:
    """A longer outage is read back at most 7 days."""
    window = read_window(make_config(**TIMED_ONLY), NOW, NOW - timedelta(days=20), TZ)

    assert window.start == NOW - OUTAGE_LOOKBACK_CAP


def test_read_window_outage_just_inside_and_outside_the_cap() -> None:
    """The cap applies to the instant the window reaches, not to the time of the last scan."""
    inside = read_window(make_config(**TIMED_ONLY), NOW, NOW - timedelta(days=7) + timedelta(hours=1), TZ)
    outside = read_window(make_config(**TIMED_ONLY), NOW, NOW - timedelta(days=7) - timedelta(hours=1), TZ)

    assert inside.start == NOW - timedelta(days=7) + timedelta(hours=1) - timedelta(minutes=30)
    assert outside.start == NOW - OUTAGE_LOOKBACK_CAP


@pytest.mark.parametrize("last_scan_delta", [timedelta(minutes=-1), timedelta(minutes=-30), timedelta(0)])
def test_read_window_recent_scan_does_not_extend(last_scan_delta: timedelta) -> None:
    """A scan at or after the window start leaves the window as it is."""
    normal = read_window(make_config(**TIMED_ONLY), NOW, None, TZ)

    assert read_window(make_config(**TIMED_ONLY), NOW, NOW + last_scan_delta, TZ) == normal


def test_read_window_outage_with_all_day_events() -> None:
    """The extension also applies on top of the all-day start (local midnight of yesterday)."""
    last_scan = datetime(2027, 3, 8, 12, 0, tzinfo=TZ)

    window = read_window(make_config(), NOW, last_scan, TZ)

    assert window.start == last_scan - timedelta(minutes=30)


def _paris(*args: int, fold: int = 0) -> datetime:
    """Return an aware Paris datetime, with the fold given for an ambiguous time."""
    return datetime(*args, tzinfo=TZ, fold=fold)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("now", "reminder", "expiry_minutes", "start", "end"),
    [
        # Spring forward (2027-03-28, 02:00 CET -> 03:00 CEST): the day has 23 hours.
        (
            _paris(2027, 3, 27, 12, 0),
            -1440,
            30,
            datetime(2027, 3, 27, 10, 30, tzinfo=UTC),
            datetime(2027, 3, 28, 11, 1, tzinfo=UTC),
        ),
        (
            _paris(2027, 3, 28, 12, 0),
            -15,
            1440,
            datetime(2027, 3, 27, 10, 0, tzinfo=UTC),
            datetime(2027, 3, 28, 10, 16, tzinfo=UTC),
        ),
        (
            _paris(2027, 3, 28, 3, 10),
            -15,
            30,
            datetime(2027, 3, 28, 0, 40, tzinfo=UTC),
            datetime(2027, 3, 28, 1, 26, tzinfo=UTC),
        ),
        # Autumn fall-back (2026-10-25, 03:00 CEST -> 02:00 CET): the day has 25 hours.
        (
            _paris(2026, 10, 24, 12, 0),
            -1440,
            30,
            datetime(2026, 10, 24, 9, 30, tzinfo=UTC),
            datetime(2026, 10, 25, 10, 1, tzinfo=UTC),
        ),
        (
            _paris(2026, 10, 25, 12, 0),
            -15,
            1440,
            datetime(2026, 10, 24, 11, 0, tzinfo=UTC),
            datetime(2026, 10, 25, 11, 16, tzinfo=UTC),
        ),
        (
            _paris(2026, 10, 25, 2, 40, fold=1),
            -15,
            30,
            datetime(2026, 10, 25, 1, 10, tzinfo=UTC),
            datetime(2026, 10, 25, 1, 56, tzinfo=UTC),
        ),
    ],
)
def test_read_window_across_a_time_change(
    now: datetime, reminder: int, expiry_minutes: int, start: datetime, end: datetime
) -> None:
    """The window is exact elapsed time across a time change, and its bounds are in UTC."""
    config = make_config(reminders=(ReminderRule(reminder, "x"),), expiry_minutes=expiry_minutes, **TIMED_ONLY)

    window = read_window(config, now, None, TZ)

    assert (window.start, window.end) == (start, end)
    assert window.start.utcoffset() == timedelta(0)
    assert window.end.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("now", "last_scan", "start"),
    [
        # The outage reaches back across the autumn change; the extension is the last scan minus the expiry.
        (
            _paris(2026, 10, 25, 12, 0),
            _paris(2026, 10, 24, 12, 0),
            datetime(2026, 10, 24, 9, 30, tzinfo=UTC),
        ),
        # An older scan is capped at exactly 7 days of elapsed time (11:00 UTC), not 7 days of wall-clock.
        (
            _paris(2026, 10, 28, 12, 0),
            _paris(2026, 10, 1, 12, 0),
            datetime(2026, 10, 21, 11, 0, tzinfo=UTC),
        ),
        # Same, across the spring change.
        (
            _paris(2027, 3, 31, 12, 0),
            _paris(2027, 3, 1, 12, 0),
            datetime(2027, 3, 24, 10, 0, tzinfo=UTC),
        ),
    ],
)
def test_read_window_outage_across_a_time_change(now: datetime, last_scan: datetime, start: datetime) -> None:
    """The outage extension and its 7-day cap are exact elapsed times in UTC."""
    window = read_window(make_config(**TIMED_ONLY), now, last_scan, TZ)

    assert window.start == start
    assert window.start.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    ("now", "start", "end"),
    [
        # 23-hour day: midnight of the 27th is CET (+1), midnight of the 30th is CEST (+2).
        pytest.param(
            _paris(2027, 3, 28, 12, 0),
            datetime(2027, 3, 26, 22, 30, tzinfo=UTC),
            datetime(2027, 3, 29, 22, 0, tzinfo=UTC),
            id="spring_forward",
        ),
        # 25-hour day: midnight of the 24th is CEST (+2), midnight of the 27th is CET (+1).
        pytest.param(
            _paris(2026, 10, 25, 12, 0),
            datetime(2026, 10, 23, 21, 30, tzinfo=UTC),
            datetime(2026, 10, 26, 23, 0, tzinfo=UTC),
            id="fall_back",
        ),
    ],
)
def test_read_window_all_day_bounds_on_a_time_change_day(now: datetime, start: datetime, end: datetime) -> None:
    """The all-day bounds are the local midnights, as exact UTC instants, on a 23 or 25-hour day."""
    window = read_window(make_config(), now, None, TZ)

    assert window.start == start
    assert window.end == end
    assert window.start.utcoffset() == timedelta(0)
    assert window.end.utcoffset() == timedelta(0)


# --- ReadWindow.covers -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (datetime(2027, 3, 10, 11, 0, tzinfo=TZ), datetime(2027, 3, 10, 11, 30, tzinfo=TZ), False),
        (
            datetime(2027, 3, 10, 11, 0, tzinfo=TZ),
            datetime(2027, 3, 10, 11, 30, tzinfo=TZ) + timedelta(seconds=1),
            True,
        ),
        (datetime(2027, 3, 10, 12, 15, tzinfo=TZ), datetime(2027, 3, 10, 13, 0, tzinfo=TZ), True),
        (datetime(2027, 3, 10, 12, 16, tzinfo=TZ), datetime(2027, 3, 10, 13, 0, tzinfo=TZ), False),
        (datetime(2027, 3, 10, 12, 15, 59, tzinfo=TZ), datetime(2027, 3, 10, 13, 0, tzinfo=TZ), True),
        (datetime(2027, 3, 1, tzinfo=TZ), datetime(2027, 3, 30, tzinfo=TZ), True),
        (datetime(2027, 3, 1, tzinfo=TZ), datetime(2027, 3, 2, tzinfo=TZ), False),
        (datetime(2027, 3, 20, tzinfo=TZ), datetime(2027, 3, 21, tzinfo=TZ), False),
    ],
)
def test_read_window_covers(start: datetime, end: datetime, expected: bool) -> None:
    """An event is covered when it ends after the window start and starts before the window end (both exclusive)."""
    window = ReadWindow(start=datetime(2027, 3, 10, 11, 30, tzinfo=TZ), end=datetime(2027, 3, 10, 12, 16, tzinfo=TZ))

    assert window.covers(make_event(start, end)) is expected


@pytest.mark.parametrize(
    ("window_start", "window_end", "start", "end", "expected"),
    [
        # The event is over before the window starts (00:30 UTC against 01:10 UTC); the wall clock says 02:40 > 02:10.
        (
            _paris(2026, 10, 25, 2, 10, fold=1),
            _paris(2026, 10, 25, 2, 50, fold=1),
            _paris(2026, 10, 25, 2, 30),
            _paris(2026, 10, 25, 2, 40),
            False,
        ),
        # The event starts after the window ends (01:15 UTC against 00:20 UTC); the wall clock says 02:15 < 02:20.
        (
            _paris(2026, 10, 25, 2, 10),
            _paris(2026, 10, 25, 2, 20),
            _paris(2026, 10, 25, 2, 15, fold=1),
            _paris(2026, 10, 25, 2, 25, fold=1),
            False,
        ),
        # The event starts in the first pass of 02:xx and ends in the second: it overlaps although it looks short.
        (
            _paris(2026, 10, 25, 2, 40, fold=1),
            _paris(2026, 10, 25, 2, 50, fold=1),
            _paris(2026, 10, 25, 2, 5),
            _paris(2026, 10, 25, 2, 45, fold=1),
            True,
        ),
        # The event ends at the window start exactly: not covered; one second later: covered.
        (
            _paris(2026, 10, 25, 2, 0, fold=1),
            _paris(2026, 10, 25, 3, 0),
            _paris(2026, 10, 25, 1, 0),
            _paris(2026, 10, 25, 2, 0, fold=1),
            False,
        ),
        (
            _paris(2026, 10, 25, 2, 0, fold=1),
            _paris(2026, 10, 25, 3, 0),
            _paris(2026, 10, 25, 1, 0),
            _paris(2026, 10, 25, 2, 0, 1, fold=1),
            True,
        ),
    ],
)
def test_read_window_covers_across_the_autumn_fold(
    window_start: datetime, window_end: datetime, start: datetime, end: datetime, expected: bool
) -> None:
    """Datetimes sharing a time zone are compared as instants, whatever their fold."""
    window = ReadWindow(start=window_start, end=window_end)

    assert window.covers(make_event(start, end)) is expected


# --- event_status ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (datetime(2027, 3, 10, 8, 59, 59, tzinfo=TZ), EventStatus.FUTURE),
        (datetime(2027, 3, 10, 9, 0, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 10, 9, 59, 59, tzinfo=TZ), EventStatus.ONGOING),
        (datetime(2027, 3, 10, 10, 0, tzinfo=TZ), EventStatus.PAST),
        (datetime(2027, 3, 11, 10, 0, tzinfo=TZ), EventStatus.PAST),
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
    assert event_status(make_event(date(2027, 3, 12), all_day=True), now) == expected


@pytest.mark.parametrize(
    ("start", "end", "now", "expected"),
    [
        # Same time zone, ambiguous 02:xx: the first pass is 00:xx UTC, the second 01:xx UTC.
        (
            _paris(2026, 10, 25, 2, 10, fold=1),
            _paris(2026, 10, 25, 2, 40, fold=1),
            _paris(2026, 10, 25, 2, 30),
            EventStatus.FUTURE,
        ),
        (
            _paris(2026, 10, 25, 2, 10),
            _paris(2026, 10, 25, 2, 20, fold=1),
            _paris(2026, 10, 25, 2, 30),
            EventStatus.ONGOING,
        ),
        (
            _paris(2026, 10, 25, 2, 10),
            _paris(2026, 10, 25, 2, 20, fold=1),
            _paris(2026, 10, 25, 2, 15, fold=1),
            EventStatus.ONGOING,
        ),
        (
            _paris(2026, 10, 25, 2, 10),
            _paris(2026, 10, 25, 2, 20, fold=1),
            _paris(2026, 10, 25, 2, 20, fold=1),
            EventStatus.PAST,
        ),
        (
            _paris(2026, 10, 25, 2, 10),
            _paris(2026, 10, 25, 2, 20),
            _paris(2026, 10, 25, 2, 15, fold=1),
            EventStatus.PAST,
        ),
        (_paris(2026, 10, 25, 2, 10), _paris(2026, 10, 25, 2, 40), _paris(2026, 10, 25, 2, 10), EventStatus.ONGOING),
    ],
)
def test_event_status_across_the_autumn_fold(
    start: datetime, end: datetime, now: datetime, expected: EventStatus
) -> None:
    """The status compares instants, not wall-clock times, even when all three share a time zone."""
    assert event_status(make_event(start, end), now) == expected


# --- choose_text -----------------------------------------------------------------------------------------------------

LATE_CONFIG = make_config(reminders=(ReminderRule(-15, "before"), ReminderRule(0, "start"), ReminderRule(30, "after")))


@pytest.mark.parametrize(
    ("step_id", "status", "expected"),
    [
        ("o-15", EventStatus.FUTURE, "before"),
        ("o0", EventStatus.FUTURE, "start"),
        ("o30", EventStatus.FUTURE, "after"),
        ("d1", EventStatus.FUTURE, "tomorrow"),
        ("d0", EventStatus.FUTURE, "today"),
        ("o-15", EventStatus.ONGOING, "ongoing"),
        ("d1", EventStatus.ONGOING, "ongoing"),
        ("o0", EventStatus.ONGOING, "start"),
        ("o30", EventStatus.ONGOING, "after"),
        ("d0", EventStatus.ONGOING, "today"),
        ("o-15", EventStatus.PAST, "past"),
        ("o0", EventStatus.PAST, "past"),
        ("o30", EventStatus.PAST, "past"),
        ("d1", EventStatus.PAST, "past"),
        ("d0", EventStatus.PAST, "past"),
        ("o99", EventStatus.PAST, "past"),
        ("o99", EventStatus.FUTURE, ""),
        ("d9", EventStatus.ONGOING, "ongoing"),
        ("d9", EventStatus.FUTURE, ""),
        ("o99", EventStatus.ONGOING, ""),
        ("", EventStatus.ONGOING, ""),
        ("x", EventStatus.ONGOING, ""),
        ("o-", EventStatus.ONGOING, ""),
        ("z5", EventStatus.ONGOING, ""),
        ("z5", EventStatus.FUTURE, ""),
    ],
)
def test_choose_text(step_id: str, status: EventStatus, expected: str) -> None:
    """The text is the rule's, the ongoing text for an early reminder after the start, the past text after the end."""
    assert choose_text(step_id, status, LATE_CONFIG) == expected


# --- hidden events (revision 17) -------------------------------------------------------------------------------------

HIDING = TitleRules.from_options(["poubelle"], "", [])
BIN_TIMED = make_event(datetime(2027, 3, 12, 9, 0, tzinfo=TZ), summary="Sortir les poubelles")
BIN_ALL_DAY = make_event(date(2027, 3, 12), all_day=True, summary="Poubelles jaunes")


def test_build_steps_gives_no_step_to_a_hidden_event_of_either_kind() -> None:
    """A hidden timed event and a hidden all-day event are planned for nobody; the others in the read keep their steps."""
    steps = build_steps([BIN_TIMED, TIMED_EVENT, BIN_ALL_DAY, ALL_DAY_EVENT], make_config(titles=HIDING), TZ)

    assert {step.event for step in steps} == {TIMED_EVENT, ALL_DAY_EVENT}
    assert [step.step_id for step in steps if step.event == TIMED_EVENT] == ["o-15", "o0"]
    assert [step.step_id for step in steps if step.event == ALL_DAY_EVENT] == ["d1", "d0"]


def test_build_steps_hides_by_pattern_too() -> None:
    """The hidden regular expression hides an event as the words do."""
    rules = TitleRules.from_options([], "^sortir", [])

    steps = build_steps([BIN_TIMED, TIMED_EVENT], make_config(titles=rules), TZ)

    assert {step.event for step in steps} == {TIMED_EVENT}


def test_build_steps_a_replacement_does_not_hide_nor_change_the_event() -> None:
    """Replacements act on the messages only: the steps carry the original event."""
    rules = TitleRules.from_options([], "", [{"search": "Dentist", "replace": "D"}])

    steps = build_steps([TIMED_EVENT], make_config(titles=rules), TZ)

    assert {step.event.summary for step in steps} == {"Dentist"}


def test_ignored_events_never_picks_a_hidden_event() -> None:
    """A hidden event of an ignored, logged kind is not logged; the others still are."""
    config = make_config(
        timed_mode=KindMode.IGNORE,
        timed_ignored_log=True,
        all_day_mode=KindMode.IGNORE,
        all_day_ignored_log=True,
        titles=HIDING,
    )
    seen: set[str] = set()

    picked = ignored_events([BIN_TIMED, TIMED_EVENT, BIN_ALL_DAY, ALL_DAY_EVENT], config, seen)

    assert picked == [TIMED_EVENT, ALL_DAY_EVENT]
    assert seen == {event_key(CALENDAR, TIMED_EVENT), event_key(CALENDAR, ALL_DAY_EVENT)}


def test_read_window_is_the_same_with_title_rules() -> None:
    """Hidden events are read and dropped later: the window does not depend on the rules."""
    last_scan = NOW - timedelta(hours=3)

    plain = read_window(make_config(), NOW, last_scan, TZ)
    hiding = read_window(make_config(titles=HIDING), NOW, last_scan, TZ)

    assert plain == hiding
