"""Reads the events of a calendar entity through the ``calendar.get_events`` action.

This is the only place that talks to the calendar. Whatever goes wrong (entity missing or unavailable, provider error,
timeout, malformed response) is reported as one ``CalendarReadError``, so a provider can never stop the loop.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from homeassistant.exceptions import ServiceNotFound

from .const import READ_TIMEOUT_S
from .models import CalendarEventData, parse_get_events_response

if TYPE_CHECKING:
    from datetime import datetime, tzinfo

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

_CALENDAR_DOMAIN = "calendar"
_GET_EVENTS_SERVICE = "get_events"


class CalendarReadError(Exception):
    """The calendar could not be read."""


def _describe(err: Exception) -> str:
    """Return a short, readable description of an error.

    Args:
        err (Exception): The error.

    Returns:
        str: The message of the error, prefixed by its type when the message is empty.

    """
    return str(err) or type(err).__name__


async def async_read_events(
    hass: HomeAssistant,
    entity_id: str,
    start: datetime,
    end: datetime,
    tz: tzinfo,
) -> list[CalendarEventData]:
    """Read the events of a calendar between two instants.

    Events that overlap the window are returned (the contract of ``calendar.get_events``). A malformed event is skipped
    by the parser; a malformed response is an error.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entity_id (str): The calendar entity to read.
        start (datetime): Start of the window (aware).
        end (datetime): End of the window (aware).
        tz (tzinfo): The time zone of Home Assistant, used to parse the events.

    Returns:
        list[CalendarEventData]: The events, in the order of the response.

    Raises:
        CalendarReadError: The calendar could not be read in ``READ_TIMEOUT_S`` seconds, or answered unusably.

    """
    try:
        async with asyncio.timeout(READ_TIMEOUT_S):
            response = await hass.services.async_call(
                _CALENDAR_DOMAIN,
                _GET_EVENTS_SERVICE,
                {"start_date_time": start, "end_date_time": end},
                target={"entity_id": entity_id},
                blocking=True,
                return_response=True,
            )
        if response is None:
            msg = f"No response from calendar.get_events for {entity_id}"
            raise CalendarReadError(msg)  # noqa: TRY301
        return parse_get_events_response(response, entity_id, tz)
    except CalendarReadError:
        raise
    except TimeoutError as err:
        msg = f"Timeout after {READ_TIMEOUT_S} s reading {entity_id}"
        raise CalendarReadError(msg) from err
    except ServiceNotFound as err:
        msg = f"Action {err.domain}.{err.service} not found"
        raise CalendarReadError(msg) from err
    except Exception as err:  # pylint: disable=broad-exception-caught
        _LOGGER.debug("Reading %s failed", entity_id, exc_info=True)
        raise CalendarReadError(_describe(err)) from err
