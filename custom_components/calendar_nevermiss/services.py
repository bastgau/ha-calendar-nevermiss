"""Actions of the Calendar NeverMiss integration.

The four actions are registered once, in ``async_setup``, so they exist whether or not a notifier is loaded; each one
looks its notifier up and raises a translated ``ServiceValidationError`` when it cannot be used. The work itself is done
by the coordinator.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

import probatio

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    NOTIFY_DOMAIN,
    SERVICE_CLEAR_QUEUE,
    SERVICE_RESEND,
    SERVICE_RUN_NOW,
    SERVICE_TEST_NOTIFICATION,
)

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse

    from .coordinator import NeverMissConfigEntry, NeverMissCoordinator

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_EVENT_KEY = "event_key"
ATTR_STEP_ID = "step_id"
ATTR_RECIPIENT = "recipient"

_RUN_NOW_SCHEMA = probatio.Schema({probatio.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})
_RESEND_SCHEMA = probatio.Schema(
    {
        probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string,
        probatio.Required(ATTR_EVENT_KEY): cv.string,
        probatio.Required(ATTR_STEP_ID): cv.string,
        probatio.Optional(ATTR_RECIPIENT): cv.entity_domain(NOTIFY_DOMAIN),
    }
)
_ENTRY_SCHEMA = probatio.Schema({probatio.Required(ATTR_CONFIG_ENTRY_ID): cv.string})


def _get_coordinator(hass: HomeAssistant, entry_id: str) -> NeverMissCoordinator:
    """Return the coordinator of a loaded notifier.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry_id (str): The id of the config entry given to the action.

    Returns:
        NeverMissCoordinator: The coordinator of the notifier.

    Raises:
        ServiceValidationError: The entry does not exist or is not a notifier (``entry_not_found``), or it is not
        loaded (``entry_not_loaded``).

    """
    entry: NeverMissConfigEntry | None = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.domain != DOMAIN:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_found",
            translation_placeholders={"entry_id": entry_id},
        )
    if entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="entry_not_loaded",
            translation_placeholders={"title": entry.title},
        )
    return entry.runtime_data


async def _async_run_now(call: ServiceCall) -> None:
    """Run a pass now, for one notifier or for every loaded one.

    A pass that is already running is not repeated (the coordinator skips it).

    Args:
        call (ServiceCall): The call; ``config_entry_id`` is optional.

    """
    hass = call.hass
    entry_id: str | None = call.data.get(ATTR_CONFIG_ENTRY_ID)
    if entry_id is not None:
        coordinators = [_get_coordinator(hass, entry_id)]
    else:
        coordinators = [entry.runtime_data for entry in hass.config_entries.async_loaded_entries(DOMAIN)]
    await asyncio.gather(*(coordinator.async_refresh() for coordinator in coordinators))


async def _async_resend(call: ServiceCall) -> None:
    """Allow a step to be sent again; it is queued again if it is still due.

    Args:
        call (ServiceCall): The call; ``config_entry_id``, ``event_key`` and ``step_id`` are required, ``recipient`` (a
        notify entity id) is optional (every recipient when absent).

    Raises:
        ServiceValidationError: Nothing was recorded for this step (``nothing_to_resend``).

    """
    coordinator = _get_coordinator(call.hass, call.data[ATTR_CONFIG_ENTRY_ID])
    removed = await coordinator.async_resend(
        call.data[ATTR_EVENT_KEY], call.data[ATTR_STEP_ID], call.data.get(ATTR_RECIPIENT)
    )
    if not removed:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="nothing_to_resend")


async def _async_clear_queue(call: ServiceCall) -> None:
    """Empty the queue of a notifier: pending steps and "missed" notices.

    Args:
        call (ServiceCall): The call; ``config_entry_id`` is required.

    """
    await _get_coordinator(call.hass, call.data[ATTR_CONFIG_ENTRY_ID]).async_clear_queue()


async def _async_test_notification(call: ServiceCall) -> ServiceResponse:
    """Send the test message to every recipient and fallback recipient of a notifier.

    Args:
        call (ServiceCall): The call; ``config_entry_id`` is required.

    Returns:
        ServiceResponse: ``{"results": {"<notify entity id>": "ok" | "<error>"}}``.

    """
    results = await _get_coordinator(call.hass, call.data[ATTR_CONFIG_ENTRY_ID]).async_test_notification()
    response: dict[str, Any] = {"results": results}
    return response


def async_register_services(hass: HomeAssistant) -> None:
    """Register the four actions of the integration.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    """
    hass.services.async_register(DOMAIN, SERVICE_RUN_NOW, _async_run_now, schema=_RUN_NOW_SCHEMA)  # pyright: ignore[reportUnknownMemberType]
    hass.services.async_register(DOMAIN, SERVICE_RESEND, _async_resend, schema=_RESEND_SCHEMA)  # pyright: ignore[reportUnknownMemberType]
    hass.services.async_register(DOMAIN, SERVICE_CLEAR_QUEUE, _async_clear_queue, schema=_ENTRY_SCHEMA)  # pyright: ignore[reportUnknownMemberType]
    hass.services.async_register(  # pyright: ignore[reportUnknownMemberType]
        DOMAIN,
        SERVICE_TEST_NOTIFICATION,
        _async_test_notification,
        schema=_ENTRY_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )
