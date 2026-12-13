"""Sends a message to a notify entity through the ``notify.send_message`` action.

This is the only place that talks to notify. A failure is reported as a ``SendResult``, never raised, so one broken
recipient cannot stop the others.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_ENTITY_ID, ATTR_FRIENDLY_NAME, STATE_UNAVAILABLE
from homeassistant.core import callback

from .catchup import SendResult
from .const import NOTIFY_DOMAIN, NOTIFY_SERVICE_SEND_MESSAGE, SEND_TIMEOUT_S, STATE_MAX_LEN

if TYPE_CHECKING:
    from collections.abc import Sequence

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


def _failure(message: str) -> SendResult:
    """Build a failed result.

    Args:
        message (str): The error message.

    Returns:
        SendResult: A failed result whose error is truncated to ``STATE_MAX_LEN`` characters.

    """
    return SendResult(ok=False, error=message[:STATE_MAX_LEN])


async def async_send(hass: HomeAssistant, entity_id: str, title: str, message: str) -> SendResult:
    """Send one message to one notify entity.

    The entity is checked first: Home Assistant silently skips a missing or unavailable target of an entity service,
    so without this check such a send would count as delivered. The message is a plain string, not a template. Never
    raises (except for the cancellation of the task).

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entity_id (str): The notify entity, e.g. ``notify.mobile_app_pixel``.
        title (str): The title; an empty title is not sent. An entity without the title feature drops it.
        message (str): The message.

    Returns:
        SendResult: ``ok`` when the action returned without error, otherwise the reason.

    """
    state = hass.states.get(entity_id) if entity_id.startswith(f"{NOTIFY_DOMAIN}.") else None
    if state is None:
        return _failure(f"Notify entity {entity_id} not found")
    if state.state == STATE_UNAVAILABLE:
        return _failure(f"Notify entity {entity_id} is unavailable")
    data: dict[str, Any] = {"message": message}
    if title:
        data["title"] = title
    try:
        async with asyncio.timeout(SEND_TIMEOUT_S):
            await hass.services.async_call(
                NOTIFY_DOMAIN,
                NOTIFY_SERVICE_SEND_MESSAGE,
                data,
                blocking=True,
                target={ATTR_ENTITY_ID: entity_id},
            )
    except TimeoutError:
        return _failure(f"Timeout after {SEND_TIMEOUT_S} s")
    except Exception as err:  # pylint: disable=broad-exception-caught
        _LOGGER.debug("Sending to %s failed", entity_id, exc_info=True)
        return _failure(f"{type(err).__name__}: {err}")
    return SendResult(ok=True)


async def async_send_each(hass: HomeAssistant, messages: Sequence[tuple[str, str, str]]) -> dict[str, str]:
    """Send messages outside the queue, one per notify entity, concurrently.

    Used by the ``test_notification`` action and by the "Test a reminder" page of the options. An entity already met
    earlier in the sequence is skipped (its first message is kept). Never raises (``async_send`` never does).

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        messages (Sequence[tuple[str, str, str]]): The messages, as ``(entity_id, title, message)``.

    Returns:
        dict[str, str]: For each entity id, in the order of its first occurrence, ``ok`` or the error; empty for an
        empty sequence.

    """
    unique: dict[str, tuple[str, str]] = {}
    for entity_id, title, message in messages:
        unique.setdefault(entity_id, (title, message))
    results = await asyncio.gather(
        *(async_send(hass, entity_id, title, message) for entity_id, (title, message) in unique.items())
    )
    return {
        entity_id: "ok" if result.ok else (result.error or "Unknown error")
        for entity_id, result in zip(unique, results, strict=True)
    }


@callback
def recipient_name(hass: HomeAssistant, entity_id: str) -> str:
    """Return the display name of a notify entity for the ``{missed_by}`` marker.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entity_id (str): The notify entity.

    Returns:
        str: The friendly name of the entity when it is a non-empty string, else its entity id. Never raises.

    """
    state = hass.states.get(entity_id)
    if state is not None:
        name = state.attributes.get(ATTR_FRIENDLY_NAME)
        if isinstance(name, str) and name:
            return name
    return entity_id
