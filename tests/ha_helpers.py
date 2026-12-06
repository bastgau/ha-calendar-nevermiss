"""Harness of the tests that run a whole notifier in a Home Assistant instance.

The calendar is a fake behind the integration's own reader (``coordinator.async_read_events``); the notify services are
real services of the instance, registered by a fake that records what they receive and can be told to fail.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from custom_components.calendar_nevermiss.calendar_reader import CalendarReadError
from custom_components.calendar_nevermiss.const import DOMAIN
from custom_components.calendar_nevermiss.coordinator import NeverMissCoordinator
from custom_components.calendar_nevermiss.models import CalendarEventData, NotifierState, event_key
from custom_components.calendar_nevermiss.store import STORAGE_MINOR_VERSION, STORAGE_VERSION, storage_key
from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError

from .helpers import CALENDAR, TZ, make_event

ENTRY_ID = "notifier_1"
CALENDAR_NAME = "Family"
NOTIFY_NAMES = ("alice", "bob", "carol", "backup")

# Europe/Paris is UTC+1 on this date: the event below runs from 08:00 to 09:00 UTC.
START_UTC = "2027-03-10 08:00:00+00:00"
EVENT = make_event(datetime(2027, 3, 10, 9, 0, tzinfo=TZ), summary="Meeting")
KEY = event_key(CALENDAR, EVENT)

# The event starts at 08:00 UTC. The default rules are o-15 (due 07:45) and o0 (due 08:00), each retried for 30 minutes.
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
T_START = "2027-03-10 08:00:30+00:00"
NOTIFY_AT = datetime.fromisoformat("2027-03-10 07:45:00+00:00")
EXPIRE_AT = datetime.fromisoformat("2027-03-10 08:15:00+00:00")

# Texts that name their kind, so that a message tells which text was chosen.
BASE_OPTIONS: dict[str, Any] = {
    "recipients": ["alice"],
    "reminders": [{"offset": -15, "text": "before {event_name}"}, {"offset": 0, "text": "start {event_name}"}],
    "all_day_reminders": [{"days": 1, "text": "tomorrow {event_name}"}, {"days": 0, "text": "today {event_name}"}],
    "title_text": "{calendar_name}",
    "ongoing_text": "ongoing {event_name}",
    "past_text": "past {event_name}",
    "missed_text": "missed {event_name} by {missed_by}",
}


@dataclass(slots=True)
class SentMessage:
    """One call of a notify service: the bare service name, the title and the message it received."""

    service: str
    title: str
    message: str


@dataclass(slots=True)
class FakeNotify:
    """The notify services of the tests: ``messages`` records every call, ``failing`` maps a service to its error."""

    messages: list[SentMessage] = field(default_factory=list[SentMessage])
    failing: dict[str, str] = field(default_factory=dict[str, str])

    def register(self, hass: HomeAssistant, names: tuple[str, ...] = NOTIFY_NAMES) -> None:
        """Register ``notify.<name>`` for each name."""

        async def handler(call: ServiceCall) -> None:
            """Record the call, or fail if the service is told to."""
            if call.service in self.failing:
                raise HomeAssistantError(self.failing[call.service])
            self.messages.append(SentMessage(call.service, call.data["title"], call.data["message"]))

        for name in names:
            hass.services.async_register("notify", name, handler)

    def to(self, service: str) -> list[SentMessage]:
        """Return the messages a service received."""
        return [message for message in self.messages if message.service == service]


@dataclass(slots=True)
class FakeCalendar:
    """The calendar behind the reader: it answers like ``calendar.get_events`` (events that overlap the window).

    ``error`` makes every read fail, ``calls`` counts the reads, ``entered`` is set when a read starts and a read waits
    for ``gate`` when there is one.
    """

    events: list[CalendarEventData] = field(default_factory=lambda: [EVENT])
    error: str | None = None
    calls: int = 0
    entered: asyncio.Event = field(default_factory=asyncio.Event)
    gate: asyncio.Event | None = None

    async def read(
        self,
        hass: HomeAssistant,
        entity_id: str,
        start: datetime,
        end: datetime,
        tz: Any,
    ) -> list[CalendarEventData]:
        """Return the events overlapping the window, or fail."""
        self.calls += 1
        self.entered.set()
        if self.gate is not None:
            await self.gate.wait()
        if self.error is not None:
            raise CalendarReadError(self.error)
        return [event for event in self.events if event.end > start and event.start < end]


def make_entry(options: dict[str, Any] | None = None, *, entry_id: str = ENTRY_ID, **fields: Any) -> MockConfigEntry:
    """Build a config entry of a notifier; the options are the base options with the given ones on top."""
    return MockConfigEntry(
        domain=DOMAIN,
        title=CALENDAR_NAME,
        data={"calendar_entity": CALENDAR},
        options={**BASE_OPTIONS, **(options or {})},
        unique_id=CALENDAR,
        entry_id=entry_id,
        **fields,
    )


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> NeverMissCoordinator:
    """Add the entry, set it up, wait for its first pass and return its coordinator."""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data


async def setup_notifier(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    now: str,
    options: dict[str, Any] | None = None,
) -> tuple[MockConfigEntry, NeverMissCoordinator]:
    """Freeze the clock at ``now``, then set up a notifier; its first pass has run when this returns."""
    freezer.move_to(now)
    entry = make_entry(options)
    return entry, await setup_entry(hass, entry)


async def advance(hass: HomeAssistant, freezer: FrozenDateTimeFactory, now: str) -> None:
    """Move the clock to ``now``, fire the timers that are due and wait for the pass they start."""
    freezer.move_to(now)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def run_minutes(hass: HomeAssistant, freezer: FrozenDateTimeFactory, first: datetime, count: int) -> None:
    """Fire the minute timer ``count`` times, at ``first`` and every minute after it."""
    for minute in range(count):
        await advance(hass, freezer, (first + timedelta(minutes=minute)).isoformat())


async def run_to_missed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, options: dict[str, Any] | None = None
) -> NeverMissCoordinator:
    """Set up at 08:00:30 with a 6 minute expiry and a fallback, then run the passes until the start step expires.

    The services that fail must be set by the caller beforehand: the start step is delivered or not, then expires
    at 08:06.
    """
    merged = {"expiry_minutes": 6, "fallback_recipients": ["backup"], **(options or {})}
    _, coordinator = await setup_notifier(hass, freezer, T_START, merged)
    await run_minutes(hass, freezer, datetime.fromisoformat("2027-03-10 08:01:00+00:00"), 6)
    return coordinator


def prefill_store(hass_storage: dict[str, Any], state: NotifierState, entry_id: str = ENTRY_ID) -> str:
    """Write a state in the mocked storage, as a previous run would have left it; return the storage key."""
    key = storage_key(entry_id)
    hass_storage[key] = {
        "version": STORAGE_VERSION,
        "minor_version": STORAGE_MINOR_VERSION,
        "key": key,
        "data": state.to_dict(),
    }
    return key


def record_events(hass: HomeAssistant, event_type: str) -> list[Event]:
    """Listen to a bus event; the returned list fills up, in the order the events are fired, once the loop has run them.

    The listener is a ``@callback``, run in the event loop in firing order. A bare ``events.append`` is not one: Home
    Assistant would run it in the executor, in worker threads that finish in any order (and possibly after the test
    reads the list). Wait with ``hass.async_block_till_done()`` before reading the list.
    """
    events: list[Event] = []

    @callback
    def record(event: Event) -> None:
        """Keep the event."""
        events.append(event)

    hass.bus.async_listen(event_type, record)
    return events
