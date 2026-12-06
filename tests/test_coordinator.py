"""Tests of the coordinator: the one-minute loop, the sends, the events, the snapshot and the actions.

The calendar is a fake behind the reader, the notify services are real services of the instance that record what they
receive; time is frozen, and a pass is started either by the timers (``async_fire_time_changed``) or by a refresh.
"""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

import asyncio
from datetime import UTC, datetime, timedelta
import logging
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss.catchup import Delivery
from custom_components.calendar_nevermiss.const import (
    ATTR_ITEMS_MAX,
    EVENT_EXPIRED,
    EVENT_FAILED,
    EVENT_SENT,
    MESSAGE_MAX_LEN,
    TITLE_MAX_LEN,
    Outcome,
)
from custom_components.calendar_nevermiss.coordinator import NeverMissCoordinator
from custom_components.calendar_nevermiss.models import NotifierState, PendingItem, event_key
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, Event, HomeAssistant
from homeassistant.helpers.update_coordinator import UpdateFailed

from .ha_helpers import (
    CALENDAR_NAME,
    ENTRY_ID,
    EVENT,
    FakeCalendar,
    FakeNotify,
    SentMessage,
    advance,
    make_entry,
    prefill_store,
    record_events,
    run_minutes,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR, TZ, make_event

COORDINATOR_LOGGER = "custom_components.calendar_nevermiss.coordinator"
KEY = event_key(CALENDAR, EVENT)

# The event starts at 08:00 UTC. The default rules are o-15 (due 07:45) and o0 (due 08:00), each retried for 30 minutes.
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
T_START = "2027-03-10 08:00:30+00:00"
# With ``expiry_hours`` 0.1 (6 minutes) the start step, due at 08:00, expires here.
T_START_EXPIRED = "2027-03-10 08:06:00+00:00"

# The two options that turn the all-day and missed machinery off, for the tests of one step.
ONLY_EARLY_STEP: dict[str, Any] = {
    "reminders": [{"offset": -15, "text": "before {event_name}"}],
    "missed_enabled": False,
}


def _at(text: str) -> datetime:
    """Return an instant given as ``YYYY-MM-DD HH:MM:SS+00:00``."""

    return datetime.fromisoformat(text)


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


async def _run_to_missed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict[str, Any] | None = None
) -> NeverMissCoordinator:
    """Set up at 08:00:30 with a 6 minute expiry and a fallback, then run the passes until the start step expires.

    The services that fail must be set by the caller beforehand: the start step is delivered or not, then expires
    at 08:06.
    """
    merged = {"expiry_hours": 0.1, "fallback_recipients": ["backup"], **(options or {})}
    _, coordinator = await setup_notifier(hass, freezer, T_START, merged)
    await run_minutes(hass, freezer, _at("2027-03-10 08:01:00+00:00"), 6)
    return coordinator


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

    assert [message.message for message in notify.to("alice")] == expected
    assert calendar.calls == 1
    assert coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == _at(now)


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


async def test_tick_while_the_lock_is_held_is_skipped(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A tick that finds the lock taken (as an action holds it while it saves) does not start a pass."""
    caplog.set_level(logging.DEBUG, logger=COORDINATOR_LOGGER)
    _, coordinator = await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")

    async with coordinator._lock:
        await advance(hass, freezer, "2027-03-10 07:31:00+00:00")

    assert calendar.calls == 1
    assert "Pass skipped: the previous one is still running" in caplog.text

    await advance(hass, freezer, "2027-03-10 07:32:00+00:00")

    assert calendar.calls == 2


async def test_run_pass_with_the_lock_taken_returns_the_current_snapshot(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A pass asked while the lock is held is skipped and answers with the snapshot as it is."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)

    async with coordinator._lock:
        snapshot = await coordinator.async_run_pass(_at(T_BEFORE))

    assert snapshot == coordinator.snapshot()
    assert calendar.calls == 1


# --- sending --------------------------------------------------------------------------------------------------------


async def test_one_failing_recipient_is_retried_alone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Of three recipients one fails: only it is retried, with its attempts and error; the others are never repeated."""
    notify.failing["bob"] = "bob is offline"
    sent = record_events(hass, EVENT_SENT)
    failed = record_events(hass, EVENT_FAILED)

    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE, {"recipients": ["alice", "bob", "carol"]})

    assert {message.service for message in notify.messages} == {"alice", "carol"}
    assert list(coordinator.state.pending) == [(KEY, "o-15", "bob")]
    item = coordinator.state.pending[(KEY, "o-15", "bob")]
    assert (item.attempts, item.last_error) == (1, "HomeAssistantError: bob is offline")
    assert coordinator.state.last_error is not None
    assert coordinator.state.last_error.recipient == "bob"
    assert coordinator.data.failing_count == 1

    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    assert item.attempts == 2
    assert [len(notify.to(name)) for name in ("alice", "bob", "carol")] == [1, 0, 1]

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:52:00+00:00")

    assert [len(notify.to(name)) for name in ("alice", "bob", "carol")] == [1, 1, 1]
    assert not coordinator.state.pending
    assert coordinator.state.last_success is not None
    assert coordinator.state.last_success.recipient == "bob"
    assert coordinator.data.failing_count == 0
    assert [(_data(event)["recipient"], _data(event)["attempts"]) for event in failed] == [("bob", 1), ("bob", 2)]
    assert [(_data(event)["recipient"], _data(event)["attempts"]) for event in sent] == [
        ("alice", 1),
        ("carol", 1),
        ("bob", 3),
    ]


async def test_event_payloads_of_sent_and_failed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The sent and failed events carry the identity of the step, the attempts and, for a failure, error and expiry."""
    notify.failing["bob"] = "offline"
    sent = record_events(hass, EVENT_SENT)
    failed = record_events(hass, EVENT_FAILED)
    common = {
        "entry_id": ENTRY_ID,
        "calendar_entity_id": CALENDAR,
        "event_key": KEY,
        "event_name": "Meeting",
        "step_id": "o-15",
        "kind": "step",
    }

    await setup_notifier(hass, freezer, T_BEFORE, {"recipients": ["alice", "bob"]})

    assert [_data(event) for event in sent] == [{**common, "recipient": "alice", "attempts": 1}]
    assert [_data(event) for event in failed] == [
        {
            **common,
            "recipient": "bob",
            "attempts": 1,
            "error": "HomeAssistantError: offline",
            "expire_at": "2027-03-10T08:15:00+00:00",
        }
    ]


async def test_retry_until_expiry_then_notices_and_expired_event(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The start step fails every minute until it expires: own notice, fallback notice and an expired event."""
    notify.failing["alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)
    failed = record_events(hass, EVENT_FAILED)
    sent = record_events(hass, EVENT_SENT)

    coordinator = await _run_to_missed(hass, freezer)

    # The step failed at 08:00 and at each of the five minutes before the sixth one expired it.
    assert [_data(event)["attempts"] for event in failed if _data(event)["kind"] == "step"] == [1, 2, 3, 4, 5, 6]
    assert not coordinator.state.pending
    assert list(coordinator.state.missed) == [(KEY, "o0", "alice")]
    assert [(m.title, m.message) for m in notify.to("backup")] == [(CALENDAR_NAME, "missed Meeting by alice")]
    assert [_data(event) for event in expired] == [
        {
            "entry_id": ENTRY_ID,
            "calendar_entity_id": CALENDAR,
            "event_key": KEY,
            "event_name": "Meeting",
            "step_id": "o0",
            "recipient": "alice",
            "kind": "step",
            "notice_created": True,
        }
    ]
    assert [(_data(event)["kind"], _data(event)["recipient"]) for event in sent] == [("missed", "backup")]
    assert [_data(event)["attempts"] for event in failed if _data(event)["kind"] == "missed"] == [1]
    notice_failure = next(_data(event) for event in failed if _data(event)["kind"] == "missed")
    assert notice_failure["expire_at"] == "2027-03-11T08:06:00+00:00"
    snapshot = coordinator.data
    assert (snapshot.pending_count, snapshot.missed_count, snapshot.failing_count) == (0, 1, 1)


async def test_expired_step_that_is_not_the_start_creates_no_notice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An early step that expires gives an expired event without notice."""
    notify.failing["alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)

    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE, {"expiry_hours": 0.1})
    await run_minutes(hass, freezer, _at("2027-03-10 07:51:00+00:00"), 6)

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
    notify.failing["alice"] = "offline"
    expired = record_events(hass, EVENT_EXPIRED)
    coordinator = await _run_to_missed(hass, freezer, {"missed_expiry_hours": 0.1})
    assert list(coordinator.state.missed) == [(KEY, "o0", "alice")]

    await run_minutes(hass, freezer, _at("2027-03-10 08:07:00+00:00"), 6)

    assert not coordinator.state.missed
    assert len(_warnings(caplog, "The missed notice for Meeting (o0) to alice expired without delivery")) == 1
    last = _data(expired[-1])
    assert (last["kind"], last["step_id"], last["recipient"]) == ("missed", "o0", "alice")
    assert "notice_created" not in last
    assert coordinator.data.missed_count == 0


async def test_missed_by_names_the_service_of_each_notice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The own notice names its recipient; the fallback notice names every recipient that missed the event."""
    notify.failing["alice"] = "offline"
    notify.failing["bob"] = "offline"

    coordinator = await _run_to_missed(hass, freezer, {"recipients": ["alice", "bob"]})

    assert [message.message for message in notify.to("backup")] == ["missed Meeting by alice, bob"]
    assert coordinator.state.missed[(KEY, "o0", "alice")].missed_by == ("alice",)
    assert coordinator.state.missed[(KEY, "o0", "bob")].missed_by == ("bob",)

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 08:07:00+00:00")

    assert sorted(message.message for message in notify.messages if message.service in ("alice", "bob")) == [
        "missed Meeting by alice",
        "missed Meeting by bob",
    ]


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
    state.last_scan_at = _at("2027-03-10 06:00:00+00:00")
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
    assert sorted(message.message.splitlines()) == ["missed Lunch (past) by alice", "missed Meeting (past) by alice"]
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
        recipient="alice",
        notify_at=_at("2027-03-10 07:45:00+00:00"),
        expire_at=_at("2027-03-10 08:15:00+00:00"),
        event=EVENT,
        created_at=_at("2027-03-10 07:45:00+00:00"),
        attempts=2,
        last_error="offline",
        last_attempt_at=_at("2027-03-10 07:49:00+00:00"),
    )
    state.pending[item.key] = item
    state.last_scan_at = _at("2027-03-10 07:49:00+00:00")
    prefill_store(hass_storage, state)
    notify.failing["alice"] = "still offline"
    failed = record_events(hass, EVENT_FAILED)
    sent = record_events(hass, EVENT_SENT)
    freezer.move_to(T_BEFORE)

    coordinator = await setup_entry(hass, make_entry())

    assert [_data(event)["attempts"] for event in failed] == [3]
    stored = coordinator.state.pending[(KEY, "o-15", "alice")]
    assert (stored.attempts, stored.last_error) == (3, "HomeAssistantError: still offline")

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert [_data(event)["attempts"] for event in sent] == [4]
    assert [message.message for message in notify.to("alice")] == ["before Meeting"]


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
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    scan = coordinator.state.last_scan_at
    assert scan == _at(T_BEFORE)

    calendar.error = "calendar offline"
    calendar.events = []
    await run_minutes(hass, freezer, _at("2027-03-10 07:51:00+00:00"), 3)

    assert list(coordinator.state.pending) == [(KEY, "o-15", "alice")]
    assert coordinator.state.pending[(KEY, "o-15", "alice")].attempts == 4
    assert not coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == scan
    assert len(_warnings(caplog, "Cannot read the calendar calendar.test: calendar offline")) == 1
    assert caplog.text.count("is still unreadable") == 2

    calendar.error = None
    calendar.events = [EVENT]
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:54:00+00:00")

    assert coordinator.data.last_read_ok
    assert coordinator.data.last_scan_at == _at("2027-03-10 07:54:00+00:00")
    assert caplog.text.count("The calendar calendar.test is readable again") == 1
    assert [message.message for message in notify.to("alice")] == ["before Meeting"]
    assert not coordinator.state.pending


async def test_deleted_event_is_cancelled_and_sent_when_it_comes_back_while_due(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An event that vanishes from a good read loses its queued step; if it returns while due, the step is sent."""
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert list(coordinator.state.pending) == [(KEY, "o-15", "alice")]

    calendar.events = []
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert not coordinator.state.pending
    assert coordinator.state.ledger[(KEY, "o-15", "alice")].outcome is Outcome.CANCELLED
    assert coordinator.data.pending_count == 0

    calendar.events = [EVENT]
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:52:00+00:00")

    assert [message.message for message in notify.to("alice")] == ["before Meeting"]
    assert coordinator.state.ledger[(KEY, "o-15", "alice")].outcome is Outcome.SENT


async def test_moved_event_cancels_its_steps_and_plans_new_ones(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An event moved to later is another event: the queued step of the old time is cancelled, nothing is due yet."""
    notify.failing["alice"] = "offline"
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

    await setup_notifier(hass, freezer, now, {**ONLY_EARLY_STEP, "expiry_hours": 1})

    assert [message.message for message in notify.to("alice")] == [expected]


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

    assert [message.title for message in notify.to("alice")] == [expected]


async def test_calendar_name_without_a_calendar_state_is_the_entity_id(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A calendar entity that has no state is named by its entity id."""
    hass.states.async_remove(CALENDAR)

    await setup_notifier(hass, freezer, T_BEFORE)

    assert [message.title for message in notify.to("alice")] == [CALENDAR]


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

    assert {(m.title, tuple(sorted(m.message.splitlines()))) for m in notify.to("alice")} == expected


async def test_title_of_a_notice_has_no_event_marker(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A message carrying a notice takes only the calendar name in its title."""
    notify.failing["alice"] = "offline"

    await _run_to_missed(hass, freezer, {"title_text": "{calendar_name}: {event_name}"})

    assert [m.title for m in notify.to("backup")] == ["Family: "]


async def test_title_and_message_are_truncated(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A title longer than 250 characters and a message longer than 4000 end with an ellipsis."""
    calendar.events = [make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="x" * 5000)]

    await setup_notifier(
        hass,
        freezer,
        T_BEFORE,
        {
            "reminders": [{"offset": -15, "text": "{event_name}"}, {"offset": 0, "text": "{event_name}"}],
            "title_text": "{event_name}",
        },
    )

    (message,) = notify.to("alice")
    assert message.title == "x" * (TITLE_MAX_LEN - 1) + "…"
    assert message.message == "x" * (MESSAGE_MAX_LEN - 1) + "…"


async def test_pass_sends_nothing_for_a_delivery_that_renders_to_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A delivery whose items vanished is skipped: nothing is sent and the step stays queued."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    freezer.move_to(T_BEFORE)

    with patch.object(coordinator, "_render_delivery", return_value=None):
        await coordinator.async_refresh()

    assert not notify.messages
    assert list(coordinator.state.pending) == [(KEY, "o-15", "alice")]


async def test_nothing_to_render_gives_no_message(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A delivery whose items are no longer queued renders nothing (a branch no path of a pass can reach)."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    delivery = Delivery("alice", step_keys=(("k", "o0", "alice"),), notice_keys=(("k", "o0", "bob"),))

    assert coordinator._render_delivery(delivery, _at(T_BEFORE), UTC, "Family") is None


# --- unexpected errors ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("target", ["read_window", "reconcile"])
async def test_unexpected_error_fails_the_update_then_recovers(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    target: str,
) -> None:
    """An error out of the planner or the catch-up fails the update and schedules a save; the next pass recovers."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    assert coordinator.last_update_success

    with (
        patch(f"{COORDINATOR_LOGGER}.{target}", side_effect=RuntimeError("boom")),
        patch.object(coordinator._store, "schedule_save") as save,
    ):
        await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert isinstance(coordinator.last_exception, UpdateFailed)
    assert "Unexpected error in the pass: RuntimeError: boom" in str(coordinator.last_exception)
    save.assert_called_once_with(coordinator.state)

    await coordinator.async_refresh()

    assert coordinator.last_update_success


async def test_error_while_sending_closes_and_saves_the_pass_then_fails_the_update(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """An error that escapes a send is logged; the pass is closed and saved, then the update fails."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    freezer.move_to(T_BEFORE)

    with (
        patch(f"{COORDINATOR_LOGGER}.async_send", side_effect=RuntimeError("send boom")),
        patch.object(coordinator._store, "schedule_save") as save,
    ):
        await coordinator.async_refresh()

    assert not coordinator.last_update_success
    assert "Unexpected error while sending" in caplog.text
    assert coordinator.state.last_scan_at == _at(T_BEFORE)
    # Once when the pass is closed, once when the error leaves it.
    save.assert_called_with(coordinator.state)
    assert not coordinator._lock.locked()


# --- the snapshot ---------------------------------------------------------------------------------------------------


async def test_snapshot_counts_caps_and_sorts_the_items(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With 25 failing steps, the snapshot counts them all and lists the first 20 by due time."""
    notify.failing["alice"] = "offline"
    starts = [datetime(2027, 3, 10, 9, 0, tzinfo=TZ) + timedelta(minutes=minute) for minute in range(25)]
    calendar.events = [make_event(start, summary=f"Event {number:02d}") for number, start in enumerate(starts)][::-1]

    _, coordinator = await setup_notifier(hass, freezer, "2027-03-10 08:10:00+00:00", ONLY_EARLY_STEP)

    snapshot = coordinator.data
    assert (snapshot.pending_count, snapshot.missed_count, snapshot.failing_count) == (25, 0, 25)
    assert len(snapshot.items) == ATTR_ITEMS_MAX
    assert [item["event_name"] for item in snapshot.items] == [f"Event {number:02d}" for number in range(20)]
    assert snapshot.items[0] == {
        "event_name": "Event 00",
        "event_key": event_key(CALENDAR, make_event(starts[0], summary="Event 00")),
        "step_id": "o-15",
        "recipient": "alice",
        "attempts": 1,
        "notify_at": "2027-03-10T07:45:00+00:00",
        "expire_at": "2027-03-10T08:15:00+00:00",
    }
    assert snapshot.last_error is not None
    assert snapshot.last_success is None
    assert snapshot.last_scan_at == _at("2027-03-10 08:10:00+00:00")
    assert snapshot.last_read_ok


async def test_snapshot_reports_the_last_success(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """After a delivery the snapshot holds it as the last success and has nothing failing."""
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    success = coordinator.data.last_success
    assert success is not None
    assert (success.recipient, success.step_id, success.event_name, success.at) == (
        "alice",
        "o-15",
        "Meeting",
        _at(T_BEFORE),
    )
    assert coordinator.data.last_error is None
    assert coordinator.data.failing_count == 0


# --- the actions ----------------------------------------------------------------------------------------------------


async def test_resend_with_nothing_to_forget_runs_no_pass(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A resend that finds no ledger entry returns 0 and does not read the calendar."""
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    assert await coordinator.async_resend(KEY, "o-15", "bob") == 0
    assert await coordinator.async_resend("unknown", "o-15", None) == 0

    assert calendar.calls == 1
    assert len(notify.to("alice")) == 1


@pytest.mark.parametrize("recipient", ["alice", None])
async def test_resend_sends_a_due_step_again(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    recipient: str | None,
) -> None:
    """A delivered step that is still due is queued again by a resend, and a pass sends it at once."""
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    assert await coordinator.async_resend(KEY, "o-15", recipient) == 1

    assert calendar.calls == 2
    assert [message.message for message in notify.to("alice")] == ["before Meeting", "before Meeting"]


async def test_resend_does_not_replay_a_step_that_is_over(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The ledger entry of a step that has expired is forgotten, but the step is not due: nothing is sent."""
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    await advance(hass, freezer, "2027-03-10 08:20:00+00:00")
    sent_so_far = len(notify.messages)

    assert await coordinator.async_resend(KEY, "o-15", None) == 1

    assert len(notify.messages) == sent_so_far
    assert (KEY, "o-15", "alice") not in coordinator.state.pending


async def test_clear_queue_dismisses_steps_and_notices(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Clearing the queue counts steps and notices, saves at once, updates the snapshot and keeps them away."""
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert (coordinator.data.pending_count, coordinator.data.failing_count) == (1, 1)

    count = await coordinator.async_clear_queue()

    assert count == 1
    assert not coordinator.state.pending
    assert coordinator.state.ledger[(KEY, "o-15", "alice")].outcome is Outcome.DISMISSED
    stored = hass_storage[storage_key(ENTRY_ID)]["data"]
    assert stored["pending"] == []
    assert {entry["outcome"] for entry in stored["ledger"] if entry["step_id"] == "o-15"} == {"dismissed"}
    assert coordinator.data.pending_count == 0
    assert coordinator.data.failing_count == 0

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert not notify.messages


async def test_clear_queue_also_clears_missed_notices(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A queued notice is counted and removed by the clearing."""
    notify.failing["alice"] = "offline"
    coordinator = await _run_to_missed(hass, freezer)
    assert coordinator.data.missed_count == 1

    assert await coordinator.async_clear_queue() == 1

    assert not coordinator.state.missed
    assert coordinator.data.missed_count == 0


async def test_test_notification_reaches_recipients_and_fallbacks(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The test message goes to every recipient and fallback recipient; the answer says how each one fared."""
    notify.failing["bob"] = "bob is down"
    _, coordinator = await setup_notifier(
        hass, freezer, T_EARLY, {"recipients": ["alice", "bob"], "fallback_recipients": ["backup"]}
    )

    result = await coordinator.async_test_notification()

    assert result == {"alice": "ok", "bob": "HomeAssistantError: bob is down", "backup": "ok"}
    expected = SentMessage("alice", "Calendar NeverMiss", "Test notification for Family.")
    assert notify.to("alice") == [expected]
    assert notify.to("backup") == [SentMessage("backup", "Calendar NeverMiss", "Test notification for Family.")]
    assert not coordinator.state.pending


# --- start and stop -------------------------------------------------------------------------------------------------


async def test_shutdown_save_waits_for_a_running_pass_and_no_pass_starts_after(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The final save waits for the pass in progress, so it holds its result; nothing starts afterwards."""
    notify.failing["alice"] = "offline"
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


async def test_start_after_the_timers_were_cancelled_does_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A start callback that was already scheduled when the entry was unloaded registers no timer and reads nothing."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    coordinator._async_cancel_timers()
    calls = calendar.calls

    await coordinator._async_started(hass)

    assert coordinator._unsub_tick is None
    assert calendar.calls == calls
