"""Tests of the coordinator: the one-minute loop, the sends, the events, the snapshot and the actions.

The calendar is a fake behind the reader, the notify services are real services of the instance that record what they
receive; time is frozen, and a pass is started either by the timers (``async_fire_time_changed``) or by a refresh.
"""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

import asyncio
from datetime import date, datetime, timedelta
import logging
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.calendar_nevermiss.const import (
    EVENT_EXPIRED,
    EVENT_FAILED,
    EVENT_SENT,
    Outcome,
)
from custom_components.calendar_nevermiss.coordinator import NeverMissCoordinator
from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState, PendingItem, event_key
from custom_components.calendar_nevermiss.sender import async_send
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed, flush_store

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from .ha_helpers import (
    CALENDAR_NAME,
    ENTRY_ID,
    EVENT,
    KEY,
    T_BEFORE,
    T_EARLY,
    T_START,
    FakeCalendar,
    FakeNotify,
    advance,
    make_entry,
    prefill_store,
    record_events,
    run_minutes,
    run_to_missed,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR, TZ, at, make_event

COORDINATOR_LOGGER = "custom_components.calendar_nevermiss.coordinator"

# With ``expiry_minutes`` 6 the start step, due at 08:00, expires here.
T_START_EXPIRED = "2027-03-10 08:06:00+00:00"

# The two options that turn the all-day and missed machinery off, for the tests of one step.
ONLY_EARLY_STEP: dict[str, Any] = {
    "reminders": [{"offset": -15, "text": "before {event_name}"}],
    "missed_enabled": False,
}


def _warnings(caplog: pytest.LogCaptureFixture, text: str) -> list[logging.LogRecord]:
    """Return the warnings of the coordinator that contain a text."""
    return [
        record
        for record in caplog.records
        if record.name == COORDINATOR_LOGGER and record.levelno == logging.WARNING and text in record.getMessage()
    ]


def _data(event: Event) -> dict[str, Any]:
    """Return the payload of a bus event as a plain dictionary."""
    return dict(event.data)


# --- the loop -------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (T_EARLY, []),
        (T_BEFORE, ["before Meeting"]),
        # Both steps are due: only the latest is sent.
        ("2027-03-10 08:10:00+00:00", ["start Meeting"]),
        # The first step has expired, the start step has not.
        ("2027-03-10 08:20:00+00:00", ["start Meeting"]),
        # Nothing depends on a timer having fired: a first run only shows what the clock implies.
        ("2027-03-10 08:45:00+00:00", []),
    ],
)
async def test_setup_shows_what_the_time_implies(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    now: str,
    expected: list[str],
) -> None:
    """The first pass, run at setup, sends exactly what the current time implies."""
    _, coordinator = await setup_notifier(hass, freezer, now)

    assert [message.message for message in notify.to("notify.alice")] == expected
    assert calendar.calls == 1
    assert coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == at(now)


async def test_pass_runs_at_second_zero_of_each_minute(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The tick is registered at second 0: nothing runs before it, one pass runs at it."""
    await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")
    assert calendar.calls == 1

    await advance(hass, freezer, "2027-03-10 07:30:59+00:00")
    assert calendar.calls == 1

    await advance(hass, freezer, "2027-03-10 07:31:00+00:00")
    assert calendar.calls == 2

    await advance(hass, freezer, "2027-03-10 07:31:30+00:00")
    assert calendar.calls == 2

    await advance(hass, freezer, "2027-03-10 07:32:00+00:00")
    assert calendar.calls == 3


async def _fire(hass: HomeAssistant, freezer: FrozenDateTimeFactory, now: str) -> None:
    """Move the clock, fire the due timers and let their jobs run, without waiting for a pass held open."""
    freezer.move_to(now)
    async_fire_time_changed(hass)
    for _ in range(5):
        await asyncio.sleep(0)


async def test_ticks_while_a_pass_is_running_are_skipped_and_never_queued(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A pass held open makes the next ticks do nothing: no second read now, no pass queued to run after it."""
    caplog.set_level(logging.DEBUG, logger=COORDINATOR_LOGGER)
    _, coordinator = await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")
    assert calendar.calls == 1
    calendar.gate = asyncio.Event()
    calendar.entered.clear()
    running = hass.async_create_task(coordinator.async_refresh())
    await calendar.entered.wait()
    assert calendar.calls == 2

    try:
        await _fire(hass, freezer, "2027-03-10 07:31:00+00:00")
        await _fire(hass, freezer, "2027-03-10 07:32:00+00:00")

        assert calendar.calls == 2
        assert caplog.text.count("Tick skipped: the previous pass is still running") == 2
    finally:
        calendar.gate.set()
    await running
    await hass.async_block_till_done(wait_background_tasks=True)

    # Only the pass that was in flight ran: the skipped ticks did not come back after it.
    assert calendar.calls == 2

    calendar.gate = None
    await advance(hass, freezer, "2027-03-10 07:33:00+00:00")

    assert calendar.calls == 3


async def test_tick_does_not_refresh_while_home_assistant_stops(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Once Home Assistant is stopping, a tick starts no pass and reads nothing."""
    _, coordinator = await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")
    assert calendar.calls == 1

    hass.set_state(CoreState.stopping)
    try:
        assert hass.is_stopping
        with patch.object(coordinator, "async_refresh", new_callable=AsyncMock) as refresh:
            await coordinator._async_tick(at("2027-03-10 07:31:00+00:00"))
        refresh.assert_not_awaited()

        await advance(hass, freezer, "2027-03-10 07:31:00+00:00")
        assert calendar.calls == 1
    finally:
        hass.set_state(CoreState.running)

    await advance(hass, freezer, "2027-03-10 07:32:00+00:00")

    assert calendar.calls == 2


# --- sending --------------------------------------------------------------------------------------------------------


async def test_one_failing_recipient_is_retried_alone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Of three recipients one fails: only it is retried, with its attempts and error; the others are never repeated."""
    notify.failing["notify.bob"] = "bob is offline"
    sent = record_events(hass, EVENT_SENT)
    failed = record_events(hass, EVENT_FAILED)

    _, coordinator = await setup_notifier(
        hass, freezer, T_BEFORE, {"recipients": ["notify.alice", "notify.bob", "notify.carol"]}
    )

    assert {message.entity_id for message in notify.messages} == {"notify.alice", "notify.carol"}
    assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.bob")]
    item = coordinator.state.pending[(KEY, "o-15", "notify.bob")]
    assert (item.attempts, item.last_error) == (1, "HomeAssistantError: bob is offline")
    assert coordinator.state.last_error is not None
    assert coordinator.state.last_error.recipient == "notify.bob"
    assert coordinator.data.failing_count == 1

    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    assert item.attempts == 2
    assert [len(notify.to(name)) for name in ("notify.alice", "notify.bob", "notify.carol")] == [1, 0, 1]

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:52:00+00:00")

    assert [len(notify.to(name)) for name in ("notify.alice", "notify.bob", "notify.carol")] == [1, 1, 1]
    assert not coordinator.state.pending
    assert coordinator.state.last_success is not None
    assert coordinator.state.last_success.recipient == "notify.bob"
    assert coordinator.data.failing_count == 0
    assert [(_data(event)["recipient"], _data(event)["attempts"]) for event in failed] == [
        ("notify.bob", 1),
        ("notify.bob", 2),
    ]
    assert [(_data(event)["recipient"], _data(event)["attempts"]) for event in sent] == [
        ("notify.alice", 1),
        ("notify.carol", 1),
        ("notify.bob", 3),
    ]


async def test_retry_until_expiry_then_notices_and_expired_event(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The start step fails every minute until it expires: own notice, fallback notice and an expired event."""
    notify.failing["notify.alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)
    failed = record_events(hass, EVENT_FAILED)
    sent = record_events(hass, EVENT_SENT)

    coordinator = await run_to_missed(hass, freezer)

    # The step failed at 08:00 and at each of the five minutes before the sixth one expired it.
    assert [_data(event)["attempts"] for event in failed if _data(event)["kind"] == "step"] == [1, 2, 3, 4, 5, 6]
    assert not coordinator.state.pending
    assert list(coordinator.state.missed) == [(KEY, "o0", "notify.alice")]
    assert [(m.title, m.message) for m in notify.to("notify.backup")] == [(CALENDAR_NAME, "missed Meeting by Alice")]
    assert [_data(event) for event in expired] == [
        {
            "entry_id": ENTRY_ID,
            "calendar_entity_id": CALENDAR,
            "event_key": KEY,
            "event_name": "Meeting",
            "step_id": "o0",
            "recipient": "notify.alice",
            "kind": "step",
            "notice_created": True,
        }
    ]
    assert [(_data(event)["kind"], _data(event)["recipient"]) for event in sent] == [("missed", "notify.backup")]
    assert [_data(event)["attempts"] for event in failed if _data(event)["kind"] == "missed"] == [1]
    notice_failure = next(_data(event) for event in failed if _data(event)["kind"] == "missed")
    assert notice_failure["expire_at"] == "2027-03-11T08:06:00+00:00"
    snapshot = coordinator.data
    assert (snapshot.pending_count, snapshot.missed_count, snapshot.failing_count) == (0, 1, 1)


async def test_expired_step_that_is_not_the_start_creates_no_notice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An early step that expires gives an expired event without notice."""
    notify.failing["notify.alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)

    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE, {"expiry_minutes": 6})
    await run_minutes(hass, freezer, at("2027-03-10 07:51:00+00:00"), 6)

    assert [(_data(event)["step_id"], _data(event)["notice_created"]) for event in expired] == [("o-15", False)]
    assert not coordinator.state.missed


async def test_missed_notice_expires_with_its_own_lifetime(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A notice that cannot be delivered is retried for its own lifetime, then dropped with a warning and an event."""
    notify.failing["notify.alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)
    coordinator = await run_to_missed(hass, freezer, {"missed_expiry_minutes": 6})
    assert list(coordinator.state.missed) == [(KEY, "o0", "notify.alice")]

    await run_minutes(hass, freezer, at("2027-03-10 08:07:00+00:00"), 6)

    assert not coordinator.state.missed
    assert len(_warnings(caplog, "The missed notice for Meeting (o0) to notify.alice expired without delivery")) == 1
    last = _data(expired[-1])
    assert (last["kind"], last["step_id"], last["recipient"]) == ("missed", "o0", "notify.alice")
    assert "notice_created" not in last
    assert coordinator.data.missed_count == 0


async def test_missed_by_names_the_notify_entity_of_each_notice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The own notice names its recipient, the fallback notice every one that missed the event (id if no state)."""
    notify.failing["notify.alice"] = "offline"
    notify.failing["notify.bob"] = "offline"

    coordinator = await run_to_missed(hass, freezer, {"recipients": ["notify.alice", "notify.bob", "notify.ghost"]})

    assert [message.message for message in notify.to("notify.backup")] == ["missed Meeting by Alice, Bob, notify.ghost"]
    assert coordinator.state.missed[(KEY, "o0", "notify.alice")].missed_by == ("notify.alice",)
    assert coordinator.state.missed[(KEY, "o0", "notify.bob")].missed_by == ("notify.bob",)

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 08:07:00+00:00")

    assert [message.message for message in notify.to("notify.bob")][-1] == "missed Meeting by Bob"


async def test_an_unavailable_recipient_is_retried_until_it_is_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An unavailable entity is not counted as delivered: the step stays queued with the reason, then goes through."""
    notify.set_available("notify.alice", available=False)
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    item = coordinator.state.pending[(KEY, "o-15", "notify.alice")]
    assert item.last_error == "Notify entity notify.alice is unavailable"
    assert not notify.messages

    notify.set_available("notify.alice", available=True)
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]
    assert not coordinator.state.pending


async def test_notice_missed_during_an_outage_is_grouped_and_no_reminder_is_stale(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """After hours without a scan, the missed starts give one grouped message and no old reminder is sent."""
    calendar.events = [EVENT, make_event(datetime(2027, 3, 10, 10, 0, tzinfo=TZ), summary="Lunch")]
    state = NotifierState.empty()
    state.last_scan_at = at("2027-03-10 06:00:00+00:00")
    prefill_store(hass_storage, state)
    expired = record_events(hass, EVENT_EXPIRED)
    freezer.move_to("2027-03-10 12:00:00+00:00")

    coordinator = await setup_entry(
        hass,
        make_entry({"group": True, "missed_text": "missed {event_name} ({status}) by {missed_by}"}),
    )

    assert len(notify.messages) == 1
    message = notify.messages[0]
    assert message.title == CALENDAR_NAME
    assert sorted(message.message.splitlines()) == ["missed Lunch (past) by Alice", "missed Meeting (past) by Alice"]
    assert not coordinator.state.pending
    assert not coordinator.state.missed
    assert sorted((_data(event)["step_id"], _data(event)["notice_created"]) for event in expired) == [
        ("o-15", False),
        ("o-15", False),
        ("o0", True),
        ("o0", True),
    ]


async def test_restart_resumes_the_attempts_of_a_stored_step(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A step stored with two failed attempts goes on counting from there after a restart."""
    state = NotifierState.empty()
    item = PendingItem(
        event_key=KEY,
        step_id="o-15",
        recipient="notify.alice",
        notify_at=at("2027-03-10 07:45:00+00:00"),
        expire_at=at("2027-03-10 08:15:00+00:00"),
        event=EVENT,
        created_at=at("2027-03-10 07:45:00+00:00"),
        attempts=2,
        last_error="offline",
        last_attempt_at=at("2027-03-10 07:49:00+00:00"),
    )
    state.pending[item.key] = item
    state.last_scan_at = at("2027-03-10 07:49:00+00:00")
    prefill_store(hass_storage, state)
    notify.failing["notify.alice"] = "still offline"
    failed = record_events(hass, EVENT_FAILED)
    sent = record_events(hass, EVENT_SENT)
    freezer.move_to(T_BEFORE)

    coordinator = await setup_entry(hass, make_entry())

    assert [_data(event)["attempts"] for event in failed] == [3]
    stored = coordinator.state.pending[(KEY, "o-15", "notify.alice")]
    assert (stored.attempts, stored.last_error) == (3, "HomeAssistantError: still offline")

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert [_data(event)["attempts"] for event in sent] == [4]
    assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]


# --- the calendar ---------------------------------------------------------------------------------------------------


async def test_calendar_read_failures_remove_nothing_and_are_logged_once(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """While the calendar cannot be read the queue is kept, one warning is logged, and recovery is logged once."""
    caplog.set_level(logging.DEBUG, logger=COORDINATOR_LOGGER)
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    scan = coordinator.state.last_scan_at
    assert scan == at(T_BEFORE)

    calendar.error = "calendar offline"
    calendar.events = []
    await run_minutes(hass, freezer, at("2027-03-10 07:51:00+00:00"), 3)

    assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.alice")]
    assert coordinator.state.pending[(KEY, "o-15", "notify.alice")].attempts == 4
    assert not coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == scan
    assert len(_warnings(caplog, "Cannot read the calendar calendar.test: calendar offline")) == 1
    assert caplog.text.count("is still unreadable") == 2

    calendar.error = None
    calendar.events = [EVENT]
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:54:00+00:00")

    assert coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == at("2027-03-10 07:54:00+00:00")
    assert caplog.text.count("The calendar calendar.test is readable again") == 1
    assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]
    assert not coordinator.state.pending


async def test_deleted_event_is_cancelled_and_sent_when_it_comes_back_while_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An event that vanishes from a good read loses its queued step; if it returns while due, the step is sent."""
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.alice")]

    calendar.events = []
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert not coordinator.state.pending
    assert coordinator.state.ledger[(KEY, "o-15", "notify.alice")].outcome is Outcome.CANCELLED
    assert coordinator.data.pending_count == 0

    calendar.events = [EVENT]
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:52:00+00:00")

    assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]
    assert coordinator.state.ledger[(KEY, "o-15", "notify.alice")].outcome is Outcome.SENT


async def test_moved_event_cancels_its_steps_and_plans_new_ones(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An event moved to later is another event: the queued step of the old time is cancelled, nothing is due yet."""
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    calendar.events = [make_event(datetime(2027, 3, 10, 12, 0, tzinfo=TZ), summary="Meeting")]
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert not coordinator.state.pending
    assert not notify.messages


# --- the texts ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("now", "end", "expected"),
    [
        (T_BEFORE, datetime(2027, 3, 10, 10, 0, tzinfo=TZ), "before Meeting"),
        ("2027-03-10 08:10:00+00:00", datetime(2027, 3, 10, 10, 0, tzinfo=TZ), "ongoing Meeting"),
        ("2027-03-10 08:10:00+00:00", datetime(2027, 3, 10, 9, 5, tzinfo=TZ), "past Meeting"),
    ],
)
async def test_text_follows_the_status_of_the_event(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    now: str,
    end: datetime,
    expected: str,
) -> None:
    """An early step uses its own text before the event, the ongoing text once started, the past text once ended."""
    calendar.events = [make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), end, summary="Meeting")]

    await setup_notifier(hass, freezer, now, {**ONLY_EARLY_STEP, "expiry_minutes": 60})

    assert [message.message for message in notify.to("notify.alice")] == [expected]


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [({"friendly_name": "Family"}, "Family"), ({}, CALENDAR), ({"friendly_name": ""}, CALENDAR)],
)
async def test_calendar_name_is_the_friendly_name_else_the_entity_id(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    attributes: dict[str, Any],
    expected: str,
) -> None:
    """The title marker ``{calendar_name}`` is the friendly name of the calendar, or its entity id."""
    hass.states.async_set(CALENDAR, "off", attributes)

    await setup_notifier(hass, freezer, T_BEFORE)

    assert [message.title for message in notify.to("notify.alice")] == [expected]


@pytest.mark.parametrize(
    ("group", "events", "expected"),
    [
        # One message per event; a lone step has the markers of its event in the title.
        (False, ["Meeting"], {("Family: Meeting", ("before Meeting",))}),
        (
            False,
            ["Meeting", "Lunch"],
            {("Family: Meeting", ("before Meeting",)), ("Family: Lunch", ("before Lunch",))},
        ),
        # Grouped: one message per recipient, one line per step, no event marker in the title (even for one step).
        (True, ["Meeting", "Lunch"], {("Family: ", ("before Lunch", "before Meeting"))}),
        (True, ["Meeting"], {("Family: ", ("before Meeting",))}),
    ],
)
async def test_group_and_title_composition(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    group: bool,
    events: list[str],
    expected: set[tuple[str, tuple[str, ...]]],
) -> None:
    """Grouping decides the number of messages; the title keeps the event markers only for a lone step."""
    calendar.events = [make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary=name) for name in events]

    await setup_notifier(
        hass, freezer, T_BEFORE, {**ONLY_EARLY_STEP, "group": group, "title_text": "{calendar_name}: {event_name}"}
    )

    assert {(m.title, tuple(sorted(m.message.splitlines()))) for m in notify.to("notify.alice")} == expected


# --- unexpected errors ----------------------------------------------------------------------------------------------


def _pass_errors(caplog: pytest.LogCaptureFixture, message: str) -> list[logging.LogRecord]:
    """Return the records of the coordinator that carry a traceback and exactly this message."""
    return [
        record
        for record in caplog.records
        if record.name == COORDINATOR_LOGGER and record.getMessage() == message and record.exc_info
    ]


async def test_unexpected_error_fails_the_update_then_recovers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An error out of the catch-up fails the update and schedules a save; the next pass recovers."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    assert coordinator.last_update_success

    with (
        patch(f"{COORDINATOR_LOGGER}.reconcile", side_effect=RuntimeError("boom")),
        patch.object(coordinator._store, "schedule_save") as save,
    ):
        await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert "Unexpected error in the pass: RuntimeError: boom" in str(coordinator.last_exception)
    save.assert_called_once_with(coordinator.state)

    await coordinator.async_refresh()

    assert coordinator.last_update_success


async def test_planning_error_is_a_failed_read_that_cancels_nothing_and_still_sends(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A bug in the planning gives no steps and no window: nothing is cancelled, the queue is sent, the update succeeds."""
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    scan = coordinator.state.last_scan_at
    assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.alice")]
    # Were the read good, the vanished event would cancel the queued step.
    calendar.events = []

    with patch(f"{COORDINATOR_LOGGER}.build_steps", side_effect=RuntimeError("plan boom")):
        await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
        await advance(hass, freezer, "2027-03-10 07:52:00+00:00")

        assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.alice")]
        assert coordinator.state.pending[(KEY, "o-15", "notify.alice")].attempts == 3
        assert (KEY, "o-15", "notify.alice") not in coordinator.state.ledger
        assert coordinator.last_update_success
        assert not coordinator.data.last_read_ok
        assert coordinator.state.last_scan_at == scan
        assert coordinator._plan_streak._running
        assert len(_pass_errors(caplog, "Unexpected error while planning the steps of calendar.test")) == 1

        # The queued step is still sent while the planning is broken.
        notify.failing.clear()
        await advance(hass, freezer, "2027-03-10 07:53:00+00:00")

        assert [message.message for message in notify.to("notify.alice")] == ["before Meeting"]
        assert not coordinator.state.pending
        assert coordinator.last_update_success
        assert not coordinator.data.last_read_ok


# --- sending: what a failure or a crash must not lose ------------------------------------------------------------------


LUNCH = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Lunch")


def _stored_ledger(hass_storage: dict[str, Any]) -> list[tuple[str, str]]:
    """Return the (step, outcome) of the ledger entries in the stored file."""
    return [(entry["step_id"], entry["outcome"]) for entry in hass_storage[storage_key(ENTRY_ID)]["data"]["ledger"]]


async def _setup_with_two_due_events(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar
) -> NeverMissCoordinator:
    """Set up before the early step is due, with two events: alice then has two deliveries to get (one per event)."""
    calendar.events = [EVENT, LUNCH]
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY, ONLY_EARLY_STEP)
    # The delayed write of the first pass would fire as soon as the clock jumps, and write whatever the state holds then.
    await flush_store(coordinator._store._store)
    freezer.move_to(T_BEFORE)
    return coordinator


async def test_second_delivery_raising_keeps_the_first_one_and_raises_after_the_save(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The delivery that raises is logged and does not undo the one before: its state, event and file are kept."""
    coordinator = await _setup_with_two_due_events(hass, freezer, calendar)
    sent = record_events(hass, EVENT_SENT)
    calls: list[str] = []

    async def flaky_send(hass_: HomeAssistant, recipient: str, title: str, message: str) -> Any:
        """Send the first message for real, raise at the second."""
        calls.append(message)
        if len(calls) == 2:
            msg = "second boom"
            raise RuntimeError(msg)
        return await async_send(hass_, recipient, title, message)

    with patch(f"{COORDINATOR_LOGGER}.async_send", new=flaky_send):
        await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert len(calls) == 2
    assert [message.message for message in notify.to("notify.alice")] == [calls[0]]
    delivered = next(
        key for key in (KEY, event_key(CALENDAR, LUNCH)) if (key, "o-15", "notify.alice") in coordinator.state.ledger
    )
    assert coordinator.state.ledger[(delivered, "o-15", "notify.alice")].outcome is Outcome.SENT
    assert [_data(event)["event_key"] for event in sent] == [delivered]
    assert [key[0] for key in coordinator.state.pending] != [delivered]
    assert len(coordinator.state.pending) == 1
    assert _stored_ledger(hass_storage) == [("o-15", "sent")]
    assert "Unexpected error while sending to notify.alice" in caplog.text
    assert not coordinator.last_update_success
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert "RuntimeError: second boom" in str(coordinator.last_exception)
    assert not coordinator._lock.locked()


async def test_a_raising_delivery_does_not_stop_the_recipients_after_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The recipients are served in parallel: one that raises leaves the others delivered."""
    _, coordinator = await setup_notifier(
        hass, freezer, T_EARLY, {**ONLY_EARLY_STEP, "recipients": ["notify.alice", "notify.bob"]}
    )
    freezer.move_to(T_BEFORE)

    async def flaky_send(hass_: HomeAssistant, recipient: str, title: str, message: str) -> Any:
        """Raise for bob only."""
        if recipient == "notify.bob":
            msg = "bob boom"
            raise RuntimeError(msg)
        return await async_send(hass_, recipient, title, message)

    with patch(f"{COORDINATOR_LOGGER}.async_send", new=flaky_send):
        await coordinator.async_refresh()

    assert [len(notify.to(name)) for name in ("notify.alice", "notify.bob")] == [1, 0]
    assert list(coordinator.state.pending) == [(KEY, "o-15", "notify.bob")]
    assert not coordinator.last_update_success


async def test_ledger_is_in_the_file_while_the_next_send_is_still_running(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A crash in the middle of a pass loses nothing already sent: the file holds it before the next send ends."""
    coordinator = await _setup_with_two_due_events(hass, freezer, calendar)
    second_started = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def slow_send(hass_: HomeAssistant, recipient: str, title: str, message: str) -> Any:
        """Send the first message at once; hold the second one."""
        nonlocal calls
        calls += 1
        if calls == 2:
            second_started.set()
            await release.wait()
        return await async_send(hass_, recipient, title, message)

    with patch(f"{COORDINATOR_LOGGER}.async_send", new=slow_send):
        refresh = hass.async_create_task(coordinator.async_refresh())
        await second_started.wait()
        try:
            assert len(notify.to("notify.alice")) == 1
            assert _stored_ledger(hass_storage) == [("o-15", "sent")]
        finally:
            release.set()
        await refresh

    assert len(notify.to("notify.alice")) == 2
    assert _stored_ledger(hass_storage) == [("o-15", "sent"), ("o-15", "sent")]


async def test_ledger_is_in_the_file_right_after_a_pass(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Right after the pass that sent, without waiting for any timer, the file holds the sent entry."""
    await setup_notifier(hass, freezer, T_BEFORE)

    assert len(notify.to("notify.alice")) == 1
    assert _stored_ledger(hass_storage) == [("o-15", "sent")]
    assert hass_storage[storage_key(ENTRY_ID)]["data"]["pending"] == []


class _Abort(BaseException):  # pylint: disable=too-few-public-methods
    """An error that is not an ``Exception`` (like a cancellation): the loop of a recipient does not catch it."""


# --- the snapshot ---------------------------------------------------------------------------------------------------


# --- the actions ----------------------------------------------------------------------------------------------------


# --- start and stop -------------------------------------------------------------------------------------------------


async def test_shutdown_save_waits_for_a_running_pass_and_no_pass_starts_after(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The final save waits for the pass in progress, so it holds its result; nothing starts afterwards."""
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    freezer.move_to(T_BEFORE)
    calendar.gate = asyncio.Event()
    calendar.entered.clear()
    refresh = hass.async_create_task(coordinator.async_refresh())
    await calendar.entered.wait()

    shutdown = hass.async_create_task(coordinator.async_shutdown_save())
    for _ in range(5):
        await asyncio.sleep(0)

    try:
        assert not shutdown.done()
        assert hass_storage[storage_key(ENTRY_ID)]["data"]["pending"] == []
    finally:
        calendar.gate.set()
    await asyncio.gather(refresh, shutdown)

    assert len(hass_storage[storage_key(ENTRY_ID)]["data"]["pending"]) == 1
    calls = calendar.calls
    await coordinator.async_refresh()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    assert calendar.calls == calls


async def test_reload_while_running_starts_the_loop_at_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A reload of a running instance runs a pass at once and leaves exactly one timer ticking."""
    entry, first = await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")
    assert calendar.calls == 1

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.runtime_data is not first
    assert calendar.calls == 2

    await advance(hass, freezer, "2027-03-10 07:31:00+00:00")

    assert calendar.calls == 3


@pytest.mark.parametrize("unload", [True, False])
async def test_loop_waits_for_home_assistant_to_start(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    unload: bool,
) -> None:
    """Before Home Assistant has started nothing runs; the start runs the first pass, unless the entry was unloaded."""
    hass.set_state(CoreState.not_running)
    freezer.move_to("2027-03-10 07:30:30+00:00")
    entry = make_entry()
    await setup_entry(hass, entry)
    assert calendar.calls == 0

    if unload:
        assert await hass.config_entries.async_unload(entry.entry_id)

    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert calendar.calls == (0 if unload else 1)
    await advance(hass, freezer, "2027-03-10 07:31:00+00:00")
    assert calendar.calls == (0 if unload else 2)


# --- ignored events ---------------------------------------------------------------------------------------------------

ALL_DAY_EVENT = make_event(date(2027, 3, 10), summary="Public holiday", all_day=True)


def _ignored_logs(caplog: pytest.LogCaptureFixture) -> list[logging.LogRecord]:
    """Return the info lines the coordinator wrote about ignored events."""
    return [
        record
        for record in caplog.records
        if record.name == COORDINATOR_LOGGER and record.levelno == logging.INFO and "Ignored" in record.getMessage()
    ]


@pytest.mark.parametrize(
    ("options", "title", "kind", "start"),
    [
        (
            {"timed_mode": "ignore", "timed_ignored_log": True},
            "Meeting",
            "timed",
            "2027-03-10T09:00:00+01:00",
        ),
        (
            {"all_day_mode": "ignore", "all_day_ignored_log": True},
            "Public holiday",
            "all-day",
            "2027-03-10",
        ),
    ],
    ids=["timed", "all_day"],
)
async def test_ignored_event_is_logged_with_its_title_start_and_kind(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
    options: dict[str, Any],
    title: str,
    kind: str,
    start: str,
) -> None:
    """An event of an ignored kind with its log flag on is logged at info: title, start (local) and kind, no recipient."""
    caplog.set_level(logging.INFO, logger=COORDINATOR_LOGGER)
    calendar.events = [EVENT, ALL_DAY_EVENT]

    await setup_notifier(hass, freezer, T_EARLY, {**options, "recipients": ["notify.alice", "notify.bob"]})

    (record,) = _ignored_logs(caplog)
    assert record.getMessage() == f'Ignored {kind} event "{title}" starting {start}'
    assert "notify.alice" not in caplog.text
    assert "notify.bob" not in caplog.text


async def test_ignored_event_is_logged_once_across_the_passes(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The same event, read again every minute, is logged on the first pass only; a new event is logged when it shows up."""
    caplog.set_level(logging.INFO, logger=COORDINATOR_LOGGER)
    await setup_notifier(hass, freezer, T_EARLY, {"timed_mode": "ignore", "timed_ignored_log": True})
    assert len(_ignored_logs(caplog)) == 1

    await run_minutes(hass, freezer, at("2027-03-10 07:31:00+00:00"), 3)
    assert len(_ignored_logs(caplog)) == 1

    calendar.events.append(make_event(datetime(2027, 3, 10, 9, 30, tzinfo=TZ), summary="Second"))
    await advance(hass, freezer, "2027-03-10 07:34:00+00:00")
    await advance(hass, freezer, "2027-03-10 07:35:00+00:00")

    assert [record.getMessage().split('"')[1] for record in _ignored_logs(caplog)] == ["Meeting", "Second"]


@pytest.mark.parametrize(
    "options",
    [
        {"timed_mode": "ignore"},
        {"all_day_mode": "ignore", "all_day_ignored_log": True},
        {"timed_ignored_log": True},
    ],
    ids=["flag_default", "other_kind_flag", "flag_without_ignore"],
)
async def test_nothing_is_logged_when_the_flag_is_off_or_the_kind_is_notified(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
    options: dict[str, Any],
) -> None:
    """No line when the log flag of the ignored kind is off, or when the kind is notified (flag or not)."""
    caplog.set_level(logging.INFO, logger=COORDINATOR_LOGGER)
    calendar.events = [EVENT]

    await setup_notifier(hass, freezer, T_EARLY, options)
    await advance(hass, freezer, "2027-03-10 07:31:00+00:00")

    assert not _ignored_logs(caplog)


async def test_ignored_timed_events_send_nothing_and_all_day_events_still_do(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Ignoring timed events silences them whatever the log flag says; the other kind is unaffected."""
    calendar.events = [EVENT, ALL_DAY_EVENT]

    await setup_notifier(hass, freezer, "2027-03-10 07:00:30+00:00", {"timed_mode": "ignore", "all_day_mode": "notify"})
    await advance(hass, freezer, "2027-03-10 07:45:00+00:00")
    await advance(hass, freezer, "2027-03-10 08:00:30+00:00")

    assert [message.message for message in notify.messages] == ["today Public holiday"]


async def test_switching_a_kind_to_ignore_drops_its_queued_steps_and_notices_at_the_reload(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The entry restarts with timed events ignored: the stored pending step and missed notice of the timed event go."""
    freezer.move_to(T_BEFORE)
    notify.failing["notify.alice"] = "offline"
    entry, first = await setup_notifier(hass, freezer, T_BEFORE)
    first.state.missed[(KEY, "o0", "notify.alice")] = MissedNotice(
        KEY,
        "o0",
        "notify.alice",
        EVENT,
        created_at=at(T_BEFORE),
        expire_at=at(T_BEFORE) + timedelta(hours=24),
        is_fallback=False,
        missed_by=("notify.alice",),
    )
    assert first.state.pending

    hass.config_entries.async_update_entry(entry, options={**entry.options, "timed_mode": "ignore"})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    second = entry.runtime_data
    assert second is not first
    assert not second.state.pending
    assert not second.state.missed


# --- hidden events and replaced titles (revision 17) -------------------------------------------------------------------

REPLACING: dict[str, Any] = {"replacements": [{"search": "Meeting", "replace": "Appointment"}]}


async def _reload_with(hass: HomeAssistant, entry: Any, **options: Any) -> NeverMissCoordinator:
    """Change options of the entry, reload it, wait for its first pass and return the new coordinator."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, **options})
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data


async def test_replaced_title_shows_in_messages_only(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Messages show the replaced title; bus events, last success, last error and the queue keep the original one."""
    notify.failing["notify.bob"] = "offline"
    sent = record_events(hass, EVENT_SENT)
    failed = record_events(hass, EVENT_FAILED)

    _, coordinator = await setup_notifier(
        hass,
        freezer,
        T_BEFORE,
        {**REPLACING, "recipients": ["notify.alice", "notify.bob"], "title_text": "{calendar_name}: {event_name}"},
    )

    assert [_data(event)["event_name"] for event in sent] == ["Meeting"]
    assert [_data(event)["event_name"] for event in failed] == ["Meeting"]
    assert coordinator.data.last_success is not None
    assert coordinator.data.last_success.event_name == "Meeting"
    assert coordinator.data.last_error is not None
    assert coordinator.data.last_error.event_name == "Meeting"
    assert [item["event_name"] for item in coordinator.data.items] == ["Meeting"]
    assert coordinator.state.pending[(KEY, "o-15", "notify.bob")].event.summary == "Meeting"
    assert [(m.title, m.message) for m in notify.to("notify.alice")] == [("Family: Appointment", "before Appointment")]


@pytest.mark.parametrize(
    "rules", [{"hidden_words": ["MEETING "]}, {"hidden_pattern": "^meet"}], ids=["word", "pattern"]
)
async def test_a_hidden_event_is_as_absent_and_the_others_are_sent(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    rules: dict[str, Any],
) -> None:
    """A hidden event gets no message, no bus event and no queue entry; the other events are unaffected."""
    calendar.events = [EVENT, make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Dentist")]
    sent = record_events(hass, EVENT_SENT)

    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE, rules)
    await advance(hass, freezer, T_START)

    assert [m.message for m in notify.to("notify.alice")] == ["before Dentist", "start Dentist"]
    assert {_data(event)["event_name"] for event in sent} == {"Dentist"}
    assert not coordinator.state.pending
    assert not coordinator.state.missed
    assert all(key[0] != KEY for key in coordinator.state.ledger)


async def test_the_queue_of_an_event_that_becomes_hidden_is_dropped_at_the_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The stored pending step and missed notice of a newly hidden event are gone after the reload, without a trace."""
    notify.failing["notify.alice"] = "offline"
    entry, first = await setup_notifier(hass, freezer, T_BEFORE)
    first.state.missed[(KEY, "o0", "notify.alice")] = MissedNotice(
        KEY,
        "o0",
        "notify.alice",
        EVENT,
        created_at=at(T_BEFORE),
        expire_at=at(T_BEFORE) + timedelta(hours=24),
        is_fallback=False,
        missed_by=("notify.alice",),
    )
    assert first.state.pending

    second = await _reload_with(hass, entry, hidden_words=["meeting"])
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert second is not first
    assert not second.state.pending
    assert not second.state.missed
    assert not second.state.ledger
    assert not notify.messages
    assert second.data.pending_count == 0


async def test_an_event_that_is_shown_again_is_sent_while_its_step_is_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Un-hiding a word at a reload sends the step that is still due."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE, {"hidden_words": ["meeting"]})
    assert not notify.messages

    await _reload_with(hass, entry, hidden_words=[])

    assert [m.message for m in notify.to("notify.alice")] == ["before Meeting"]


async def test_a_failing_ignored_logging_changes_nothing_of_the_pass(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A bug in the logging of ignored events does not stop the steps, nor the update."""
    with patch(f"{COORDINATOR_LOGGER}.ignored_events", side_effect=RuntimeError("logging boom")):
        _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
        await advance(hass, freezer, T_START)

    assert [m.message for m in notify.to("notify.alice")] == ["before Meeting", "start Meeting"]
    assert coordinator.last_update_success
    assert coordinator.data.last_read_ok
