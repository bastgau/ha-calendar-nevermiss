"""Sends a message through a ``notify.<service>`` action.

This is the only place that talks to the notify services. A failure is reported as a ``SendResult``, never raised, so
one broken recipient cannot stop the others.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from homeassistant.exceptions import ServiceNotFound

from .catchup import SendResult
from .const import EXCLUDED_NOTIFY_SERVICES, NOTIFY_DOMAIN, SEND_TIMEOUT_S, STATE_MAX_LEN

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


async def async_send(hass: HomeAssistant, service: str, title: str, message: str) -> SendResult:
    """Send one message to one notify service.

    The message is a plain string, not a template. Never raises (except for the cancellation of the task).

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        service (str): The bare service name, e.g. ``mobile_app_pixel``.
        title (str): The title; an empty title is sent as an empty string.
        message (str): The message.

    Returns:
        SendResult: ``ok`` when the service returned without error, otherwise the reason.

    """
    try:
        async with asyncio.timeout(SEND_TIMEOUT_S):
            await hass.services.async_call(
                NOTIFY_DOMAIN,
                service,
                {"message": message, "title": title},
                blocking=True,
            )
    except ServiceNotFound:
        return _failure(f"Service notify.{service} not found")
    except TimeoutError:
        return _failure(f"Timeout after {SEND_TIMEOUT_S} s")
    except Exception as err:  # pylint: disable=broad-exception-caught
        _LOGGER.debug("Sending to notify.%s failed", service, exc_info=True)
        return _failure(f"{type(err).__name__}: {err}")
    return SendResult(ok=True)


async def async_send_each(hass: HomeAssistant, messages: Sequence[tuple[str, str, str]]) -> dict[str, str]:
    """Send messages outside the queue, one per service, concurrently.

    Used by the ``test_notification`` action and by the "Test a reminder" page of the options. A service already met
    earlier in the sequence is skipped (its first message is kept). Never raises (``async_send`` never does).

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        messages (Sequence[tuple[str, str, str]]): The messages, as ``(service, title, message)``.

    Returns:
        dict[str, str]: For each service, in the order of its first occurrence, ``ok`` or the error; empty for an
        empty sequence.

    """
    unique: dict[str, tuple[str, str]] = {}
    for service, title, message in messages:
        unique.setdefault(service, (title, message))
    results = await asyncio.gather(
        *(async_send(hass, service, title, message) for service, (title, message) in unique.items())
    )
    return {
        service: "ok" if result.ok else (result.error or "Unknown error")
        for service, result in zip(unique, results, strict=True)
    }


def available_notify_services(hass: HomeAssistant) -> list[str]:
    """Return the notify services that can be used as recipients.

    Args:
        hass (HomeAssistant): The Home Assistant instance.

    Returns:
        list[str]: The bare service names, sorted, without the entity-targeted ones (``EXCLUDED_NOTIFY_SERVICES``).

    """
    services = hass.services.async_services_for_domain(NOTIFY_DOMAIN)
    return sorted(name for name in services if name not in EXCLUDED_NOTIFY_SERVICES)
