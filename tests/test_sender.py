"""Tests of the sender: the ``notify.send_message`` call on a notify entity, its pre-check and its error mapping."""

import asyncio
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss import sender
from custom_components.calendar_nevermiss.catchup import SendResult
from custom_components.calendar_nevermiss.const import STATE_MAX_LEN
from custom_components.calendar_nevermiss.sender import async_send, async_send_each, recipient_name
import pytest

from homeassistant.components.notify import NotifyEntityFeature
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant

from .ha_helpers import FakeNotify, FakeNotifyEntity, SentMessage, record_events

ALICE = "notify.alice"
BOB = "notify.bob"


async def test_send_success(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The entity receives the message and the title through ``notify.send_message``; the result is ``ok``."""
    result = await async_send(hass, ALICE, "Title", "Message")

    assert result == SendResult(ok=True)
    assert notify.messages == [SentMessage(ALICE, "Title", "Message")]


async def test_send_targets_the_entity_only(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The other notify entities receive nothing."""
    await async_send(hass, BOB, "T", "M")

    assert [message.entity_id for message in notify.messages] == [BOB]


async def test_send_calls_the_entity_service_with_the_target(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The call is ``notify.send_message`` with ``message`` and ``title`` as data and the entity as target."""
    calls = record_events(hass, "call_service")

    await async_send(hass, ALICE, "Title", "Message")
    await hass.async_block_till_done()

    assert len(calls) == 1
    data = calls[0].data
    assert (data["domain"], data["service"]) == ("notify", "send_message")
    assert data["service_data"] == {"message": "Message", "title": "Title", "entity_id": ALICE}


async def test_send_empty_title_is_not_sent(hass: HomeAssistant, notify: FakeNotify) -> None:
    """An empty title is left out: the entity gets no title."""
    result = await async_send(hass, ALICE, "", "Message")

    assert result.ok
    assert notify.messages == [SentMessage(ALICE, None, "Message")]


async def test_send_title_is_dropped_by_an_entity_without_the_title_feature(hass: HomeAssistant) -> None:
    """Home Assistant silently drops the title for an entity that does not support it (accepted, decision N-b)."""
    fake = FakeNotify()
    await fake.register(hass, (ALICE,), NotifyEntityFeature(0))

    result = await async_send(hass, ALICE, "Title", "Message")

    assert result.ok
    assert fake.messages == [SentMessage(ALICE, None, "Message")]


@pytest.mark.parametrize("entity_id", ["alice", "light.alice", "notify.ghost", "", "send_message"])
async def test_send_entity_not_found_calls_nothing(hass: HomeAssistant, notify: FakeNotify, entity_id: str) -> None:
    """A bare name, another domain or an entity without state is a failed result, and nothing is sent."""
    hass.states.async_set("light.alice", "on")

    result = await async_send(hass, entity_id, "T", "M")

    assert result == SendResult(ok=False, error=f"Notify entity {entity_id} not found")
    assert not notify.messages


async def test_send_unavailable_entity_calls_nothing(hass: HomeAssistant, notify: FakeNotify) -> None:
    """An unavailable entity is a failed result, not a silent skip counted as delivered."""
    notify.set_available(ALICE, available=False)
    assert hass.states.get(ALICE).state == STATE_UNAVAILABLE  # type: ignore[union-attr]

    result = await async_send(hass, ALICE, "T", "M")

    assert result == SendResult(ok=False, error=f"Notify entity {ALICE} is unavailable")
    assert not notify.messages


async def test_send_works_again_when_the_entity_comes_back(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The check follows the current state."""
    notify.set_available(ALICE, available=False)
    notify.set_available(ALICE, available=True)

    assert (await async_send(hass, ALICE, "T", "M")).ok
    assert len(notify.messages) == 1


async def test_send_unknown_state_is_sent(hass: HomeAssistant, notify: FakeNotify) -> None:
    """``unknown`` is the normal state of a notify entity that never notified: it is sent through."""
    assert hass.states.get(ALICE).state == "unknown"  # type: ignore[union-attr]

    assert (await async_send(hass, ALICE, "T", "M")).ok
    assert len(notify.messages) == 1


@pytest.mark.parametrize(
    ("error", "expected"),
    [("device offline", "HomeAssistantError: device offline"), ("", "HomeAssistantError: ")],
)
async def test_send_entity_error(hass: HomeAssistant, notify: FakeNotify, error: str, expected: str) -> None:
    """An error raised by the entity is a failed result with the type and the message."""
    notify.failing[ALICE] = error

    assert await async_send(hass, ALICE, "T", "M") == SendResult(ok=False, error=expected)


async def test_send_unexpected_error_is_reported(hass: HomeAssistant, notify: FakeNotify) -> None:
    """Any exception of the call is a failed result, never raised."""
    with patch.object(FakeNotifyEntity, "async_send_message", side_effect=RuntimeError("boom")):
        result = await async_send(hass, ALICE, "T", "M")

    assert result == SendResult(ok=False, error="RuntimeError: boom")


async def test_send_timeout(hass: HomeAssistant, notify: FakeNotify) -> None:
    """A send slower than ``SEND_TIMEOUT_S`` is a failed result mentioning the timeout."""

    async def slow(*args: Any, **kwargs: Any) -> None:
        """Never answer in time."""
        await asyncio.sleep(10)

    with patch.object(sender, "SEND_TIMEOUT_S", 0.01), patch.object(FakeNotifyEntity, "async_send_message", new=slow):
        result = await async_send(hass, ALICE, "T", "M")

    assert result == SendResult(ok=False, error="Timeout after 0.01 s")


async def test_send_error_is_truncated(hass: HomeAssistant, notify: FakeNotify) -> None:
    """A long error message is cut to ``STATE_MAX_LEN`` characters, and so is the "not found" text."""
    notify.failing[ALICE] = "x" * 1000

    result = await async_send(hass, ALICE, "T", "M")
    missing = await async_send(hass, "notify." + "y" * 400, "T", "M")

    assert not result.ok
    assert result.error is not None
    assert len(result.error) == STATE_MAX_LEN == 255
    assert result.error.startswith("HomeAssistantError: xxx")
    assert missing.error is not None
    assert len(missing.error) == STATE_MAX_LEN


async def test_send_cancellation_propagates(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The cancellation of the task is not swallowed."""
    started = asyncio.Event()

    async def wait(*args: Any, **kwargs: Any) -> None:
        """Wait to be cancelled."""
        started.set()
        await asyncio.sleep(10)

    with patch.object(FakeNotifyEntity, "async_send_message", new=wait):
        task = hass.async_create_task(async_send(hass, ALICE, "T", "M"))
        await started.wait()
        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task


# --- async_send_each --------------------------------------------------------------------------------------------------


async def test_send_each_without_a_message_is_empty(hass: HomeAssistant) -> None:
    """No message, no call, an empty answer."""
    assert await async_send_each(hass, []) == {}


async def test_send_each_answers_ok_or_the_error_in_the_order_of_the_messages(
    hass: HomeAssistant, notify: FakeNotify
) -> None:
    """One entry per entity id in the order of the messages; a failing entity does not stop the other."""
    notify.failing[BOB] = "down"

    results = await async_send_each(
        hass, [(BOB, "T1", "M1"), (ALICE, "T2", "M2"), ("notify.ghost", "T3", "M3"), ("alice", "T4", "M4")]
    )

    assert list(results) == [BOB, ALICE, "notify.ghost", "alice"]
    assert results == {
        BOB: "HomeAssistantError: down",
        ALICE: "ok",
        "notify.ghost": "Notify entity notify.ghost not found",
        "alice": "Notify entity alice not found",
    }
    assert notify.messages == [SentMessage(ALICE, "T2", "M2")]


async def test_send_each_sends_an_entity_once_with_its_first_message(hass: HomeAssistant, notify: FakeNotify) -> None:
    """An entity met twice is skipped the second time; its position is that of its first message."""
    results = await async_send_each(hass, [(ALICE, "T1", "first"), (BOB, "T2", "other"), (ALICE, "T3", "second")])

    assert results == {ALICE: "ok", BOB: "ok"}
    assert list(results) == [ALICE, BOB]
    assert sorted((message.entity_id, message.message) for message in notify.messages) == [
        (ALICE, "first"),
        (BOB, "other"),
    ]


async def test_send_each_runs_the_sends_concurrently(hass: HomeAssistant, notify: FakeNotify) -> None:
    """Each send waits for the other to start: sent one after the other, they would deadlock until the timeout."""
    started = {ALICE: asyncio.Event(), BOB: asyncio.Event()}
    other = {ALICE: BOB, BOB: ALICE}

    async def call(self: FakeNotifyEntity, message: str, title: str | None = None) -> None:
        """Signal the start, then wait for the other entity."""
        started[self.entity_id].set()
        async with asyncio.timeout(5):
            await started[other[self.entity_id]].wait()

    with patch.object(FakeNotifyEntity, "async_send_message", new=call):
        results = await async_send_each(hass, [(ALICE, "T", "M"), (BOB, "T", "M")])

    assert results == {ALICE: "ok", BOB: "ok"}


@pytest.mark.parametrize("error", [None, ""])
async def test_send_each_names_a_failure_without_a_message_unknown_error(
    hass: HomeAssistant, error: str | None
) -> None:
    """A failed result with no error text is reported as ``Unknown error``."""
    with patch.object(sender, "async_send", return_value=SendResult(ok=False, error=error)):
        results = await async_send_each(hass, [(ALICE, "T", "M")])

    assert results == {ALICE: "Unknown error"}


# --- recipient_name ---------------------------------------------------------------------------------------------------


async def test_recipient_name_is_the_friendly_name(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The friendly name of the entity, read again at each call."""
    assert recipient_name(hass, ALICE) == "Alice"

    notify.rename(ALICE, "Alice's phone")

    assert recipient_name(hass, ALICE) == "Alice's phone"


@pytest.mark.parametrize("attributes", [{}, {"friendly_name": ""}, {"friendly_name": 5}, {"friendly_name": None}])
async def test_recipient_name_without_a_usable_friendly_name_is_the_entity_id(
    hass: HomeAssistant, attributes: dict[str, Any]
) -> None:
    """No friendly name, an empty one or one that is not text gives the entity id."""
    hass.states.async_set("notify.nameless", "unknown", attributes)

    assert recipient_name(hass, "notify.nameless") == "notify.nameless"


async def test_recipient_name_without_a_state_is_the_entity_id(hass: HomeAssistant) -> None:
    """An entity that has no state shows as its id."""
    assert recipient_name(hass, "notify.ghost") == "notify.ghost"
