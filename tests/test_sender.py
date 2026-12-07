"""Tests of the sender: the ``notify.<service>`` call, its error mapping and the service listing."""

import asyncio
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss import sender
from custom_components.calendar_nevermiss.catchup import SendResult
from custom_components.calendar_nevermiss.const import STATE_MAX_LEN
from custom_components.calendar_nevermiss.sender import async_send, async_send_each, available_notify_services
import pytest

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError


def _register(hass: HomeAssistant, name: str, calls: list[ServiceCall] | None = None, handler: Any = None) -> None:
    """Register a fake ``notify.<name>``, recording its calls."""

    async def default_handler(call: ServiceCall) -> None:
        """Accept the call."""
        if calls is not None:
            calls.append(call)

    hass.services.async_register("notify", name, handler or default_handler)


async def test_send_success(hass: HomeAssistant) -> None:
    """The service receives the message and the title; the result is ``ok``."""
    calls: list[ServiceCall] = []
    _register(hass, "alice", calls)
    _register(hass, "bob")

    result = await async_send(hass, "alice", "Title", "Message")

    assert result == SendResult(ok=True)
    assert len(calls) == 1
    assert dict(calls[0].data) == {"message": "Message", "title": "Title"}


async def test_send_empty_title_is_sent_as_empty_string(hass: HomeAssistant) -> None:
    """An empty title is passed on as an empty string."""
    calls: list[ServiceCall] = []
    _register(hass, "alice", calls)

    result = await async_send(hass, "alice", "", "Message")

    assert result.ok
    assert calls[0].data["title"] == ""


async def test_send_service_not_found(hass: HomeAssistant) -> None:
    """A missing service is a failed result naming it, not an exception."""
    result = await async_send(hass, "ghost", "T", "M")

    assert result == SendResult(ok=False, error="Service notify.ghost not found")


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (HomeAssistantError("device offline"), "HomeAssistantError: device offline"),
        (RuntimeError("boom"), "RuntimeError: boom"),
        (ValueError(), "ValueError: "),
    ],
)
async def test_send_handler_error(hass: HomeAssistant, error: Exception, expected: str) -> None:
    """Any error of the handler is a failed result with the type and the message."""

    async def handler(call: ServiceCall) -> None:
        """Fail with the parametrized error."""
        raise error

    _register(hass, "alice", handler=handler)

    result = await async_send(hass, "alice", "T", "M")

    assert result == SendResult(ok=False, error=expected)


async def test_send_timeout(hass: HomeAssistant) -> None:
    """A handler slower than ``SEND_TIMEOUT_S`` is a failed result mentioning the timeout."""

    async def handler(call: ServiceCall) -> None:
        """Never answer in time."""
        await asyncio.sleep(10)

    _register(hass, "alice", handler=handler)

    with patch.object(sender, "SEND_TIMEOUT_S", 0.01):
        result = await async_send(hass, "alice", "T", "M")

    assert result == SendResult(ok=False, error="Timeout after 0.01 s")


async def test_send_error_is_truncated(hass: HomeAssistant) -> None:
    """A long error message is cut to ``STATE_MAX_LEN`` characters."""

    async def handler(call: ServiceCall) -> None:
        """Fail with a very long message."""
        msg = "x" * 1000
        raise HomeAssistantError(msg)

    _register(hass, "alice", handler=handler)

    result = await async_send(hass, "alice", "T", "M")

    assert not result.ok
    assert result.error is not None
    assert len(result.error) == STATE_MAX_LEN == 255
    assert result.error.startswith("HomeAssistantError: xxx")


async def test_send_cancellation_propagates(hass: HomeAssistant) -> None:
    """The cancellation of the task is not swallowed."""
    started = asyncio.Event()

    async def handler(call: ServiceCall) -> None:
        """Wait to be cancelled."""
        started.set()
        await asyncio.sleep(10)

    _register(hass, "alice", handler=handler)

    task = hass.async_create_task(async_send(hass, "alice", "T", "M"))
    await started.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_available_notify_services_sorted_and_filtered(hass: HomeAssistant) -> None:
    """The names are sorted and the entity-targeted ``send_message`` is left out."""
    for name in ("zoe", "send_message", "alice", "mobile_app_pixel"):
        _register(hass, name)

    assert available_notify_services(hass) == ["alice", "mobile_app_pixel", "zoe"]


async def test_available_notify_services_empty(hass: HomeAssistant) -> None:
    """No notify service gives an empty list."""
    assert available_notify_services(hass) == []


async def test_available_notify_services_only_excluded(hass: HomeAssistant) -> None:
    """A domain holding only ``send_message`` gives an empty list."""
    _register(hass, "send_message")

    assert available_notify_services(hass) == []


# --- async_send_each --------------------------------------------------------------------------------------------------


async def test_send_each_without_a_message_is_empty(hass: HomeAssistant) -> None:
    """No message, no call, an empty answer."""
    assert await async_send_each(hass, []) == {}


async def test_send_each_answers_ok_or_the_error_in_the_order_of_the_messages(hass: HomeAssistant) -> None:
    """One entry per service in the order of the messages; a failing service does not stop the other."""
    calls: list[ServiceCall] = []

    async def failing(call: ServiceCall) -> None:
        """Fail like a broken integration."""
        msg = "down"
        raise HomeAssistantError(msg)

    _register(hass, "alice", calls)
    _register(hass, "bob", handler=failing)

    results = await async_send_each(hass, [("bob", "T1", "M1"), ("alice", "T2", "M2"), ("ghost", "T3", "M3")])

    assert list(results) == ["bob", "alice", "ghost"]
    assert results == {
        "bob": "HomeAssistantError: down",
        "alice": "ok",
        "ghost": "Service notify.ghost not found",
    }
    assert [dict(call.data) for call in calls] == [{"message": "M2", "title": "T2"}]


async def test_send_each_sends_a_service_once_with_its_first_message(hass: HomeAssistant) -> None:
    """A service met twice is skipped the second time; its position is that of its first message."""
    calls: list[ServiceCall] = []
    _register(hass, "alice", calls)
    _register(hass, "bob", calls)

    results = await async_send_each(hass, [("alice", "T1", "first"), ("bob", "T2", "other"), ("alice", "T3", "second")])

    assert results == {"alice": "ok", "bob": "ok"}
    assert list(results) == ["alice", "bob"]
    assert sorted((call.service, call.data["message"]) for call in calls) == [("alice", "first"), ("bob", "other")]


async def test_send_each_runs_the_sends_concurrently(hass: HomeAssistant) -> None:
    """Each handler waits for the other to start: sent one after the other, they would deadlock until the timeout."""
    started = {"alice": asyncio.Event(), "bob": asyncio.Event()}

    def waiting_for(own: str, other: str) -> Any:
        """Return a handler that signals its start, then needs the other one to have started."""

        async def handler(call: ServiceCall) -> None:
            """Signal, then wait for the other service."""
            started[own].set()
            async with asyncio.timeout(5):
                await started[other].wait()

        return handler

    _register(hass, "alice", handler=waiting_for("alice", "bob"))
    _register(hass, "bob", handler=waiting_for("bob", "alice"))

    results = await async_send_each(hass, [("alice", "T", "M"), ("bob", "T", "M")])

    assert results == {"alice": "ok", "bob": "ok"}


@pytest.mark.parametrize("error", [None, ""])
async def test_send_each_names_a_failure_without_a_message_unknown_error(
    hass: HomeAssistant, error: str | None
) -> None:
    """A failed result with no error text is reported as ``Unknown error``."""
    with patch.object(sender, "async_send", return_value=SendResult(ok=False, error=error)):
        results = await async_send_each(hass, [("alice", "T", "M")])

    assert results == {"alice": "Unknown error"}
