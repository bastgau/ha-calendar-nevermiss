"""Tests of the calendar reader: the ``calendar.get_events`` call and the mapping of its errors."""

import asyncio
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.calendar_nevermiss import calendar_reader
from custom_components.calendar_nevermiss.calendar_reader import CalendarReadError, async_read_events, calendar_name
import pytest

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError

from .helpers import CALENDAR, TZ, load_fixture

START = datetime(2027, 3, 10, 0, 0, tzinfo=TZ)
END = START + timedelta(days=2)


def _register(hass: HomeAssistant, handler: Any) -> None:
    """Register a fake ``calendar.get_events`` answering with a response."""
    hass.services.async_register("calendar", "get_events", handler, supports_response=SupportsResponse.ONLY)


async def test_read_events_happy_path(hass: HomeAssistant) -> None:
    """The events of the response are parsed and the action receives the window and the entity."""
    calls: list[ServiceCall] = []

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Answer with the timed fixture."""
        calls.append(call)
        return load_fixture("get_events_timed.json")

    _register(hass, handler)

    events = await async_read_events(hass, CALENDAR, START, END, TZ)

    assert [event.summary for event in events] == ["Dentist", "Team call"]
    assert events[0].start == datetime(2027, 3, 10, 9, 0, tzinfo=TZ)
    assert len(calls) == 1
    assert calls[0].data["start_date_time"] == START
    assert calls[0].data["end_date_time"] == END
    assert calls[0].data["entity_id"] == CALENDAR


async def test_read_events_skips_malformed_items(hass: HomeAssistant) -> None:
    """A malformed event is skipped, the others are kept."""

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Answer with the malformed fixture."""
        return load_fixture("get_events_malformed.json")

    _register(hass, handler)

    events = await async_read_events(hass, CALENDAR, START, END, TZ)

    assert all(event.summary for event in events)


async def test_read_events_service_missing(hass: HomeAssistant) -> None:
    """A missing ``calendar.get_events`` is a ``CalendarReadError`` naming the action."""
    with pytest.raises(CalendarReadError, match=r"calendar\.get_events not found"):
        await async_read_events(hass, CALENDAR, START, END, TZ)


async def test_read_events_home_assistant_error(hass: HomeAssistant) -> None:
    """A ``HomeAssistantError`` of the provider is mapped to a ``CalendarReadError`` keeping its message."""

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Fail like a provider."""
        msg = "provider down"
        raise HomeAssistantError(msg)

    _register(hass, handler)

    with pytest.raises(CalendarReadError, match="provider down") as excinfo:
        await async_read_events(hass, CALENDAR, START, END, TZ)

    assert isinstance(excinfo.value.__cause__, HomeAssistantError)


async def test_read_events_empty_error_message(hass: HomeAssistant) -> None:
    """An error without a message is described by its type."""

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Fail without a message."""
        raise HomeAssistantError

    _register(hass, handler)

    with pytest.raises(CalendarReadError, match="HomeAssistantError"):
        await async_read_events(hass, CALENDAR, START, END, TZ)


async def test_read_events_timeout(hass: HomeAssistant) -> None:
    """A handler slower than ``READ_TIMEOUT_S`` is a ``CalendarReadError`` mentioning the timeout."""

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Never answer in time."""
        await asyncio.sleep(10)
        return {}

    _register(hass, handler)

    with (
        patch.object(calendar_reader, "READ_TIMEOUT_S", 0.01),
        pytest.raises(CalendarReadError, match=r"Timeout after 0\.01 s"),
    ):
        await async_read_events(hass, CALENDAR, START, END, TZ)


@pytest.mark.parametrize(
    "response",
    [
        {},
        {"calendar.other": {"events": []}},
        {CALENDAR: {}},
        {CALENDAR: {"events": "not a list"}},
        {CALENDAR: {"events": {"a": 1}}},
        {CALENDAR: None},
    ],
)
async def test_read_events_malformed_response(hass: HomeAssistant, response: dict[str, Any]) -> None:
    """A response without the entity key, or with events that are not a list, is a ``CalendarReadError``."""

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Answer with the parametrized response."""
        return response

    _register(hass, handler)

    with pytest.raises(CalendarReadError):
        await async_read_events(hass, CALENDAR, START, END, TZ)


async def test_read_events_no_response(hass: HomeAssistant) -> None:
    """A call that returns ``None`` is a ``CalendarReadError``."""
    with (
        patch.object(type(hass.services), "async_call", AsyncMock(return_value=None)),
        pytest.raises(CalendarReadError, match="No response"),
    ):
        await async_read_events(hass, CALENDAR, START, END, TZ)


async def test_read_events_cancellation_propagates(hass: HomeAssistant) -> None:
    """The cancellation of the task is not swallowed."""
    started = asyncio.Event()

    async def handler(call: ServiceCall) -> dict[str, Any]:
        """Wait to be cancelled."""
        started.set()
        await asyncio.sleep(10)
        return {}

    _register(hass, handler)

    task = hass.async_create_task(async_read_events(hass, CALENDAR, START, END, TZ))
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_read_events_handler_returns_none(hass: HomeAssistant) -> None:
    """A handler that answers ``None`` is a ``CalendarReadError``, whichever layer rejects it."""

    async def handler(call: ServiceCall) -> None:
        """Answer nothing."""

    _register(hass, handler)

    with pytest.raises(CalendarReadError):
        await async_read_events(hass, CALENDAR, START, END, TZ)


# --- calendar_name ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("attributes", "expected"),
    [
        ({"friendly_name": "Family"}, "Family"),
        ({}, CALENDAR),
        ({"friendly_name": ""}, CALENDAR),
        ({"friendly_name": None}, CALENDAR),
        ({"friendly_name": 42}, CALENDAR),
    ],
    ids=["friendly_name", "none", "empty", "null", "not_a_string"],
)
async def test_calendar_name_is_the_friendly_name_else_the_entity_id(
    hass: HomeAssistant, attributes: dict[str, Any], expected: str
) -> None:
    """The name is the friendly name when it is a non-empty string, else the entity id."""
    hass.states.async_set(CALENDAR, "off", attributes)

    assert calendar_name(hass, CALENDAR) == expected


async def test_calendar_name_without_a_state_is_the_entity_id(hass: HomeAssistant) -> None:
    """A calendar entity that has no state is named by its entity id."""
    assert calendar_name(hass, CALENDAR) == CALENDAR
