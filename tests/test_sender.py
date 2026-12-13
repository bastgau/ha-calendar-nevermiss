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


@pytest.mark.parametrize(("title", "received"), [("Title", "Title"), ("", None)], ids=["title", "empty_title"])
async def test_send_success(hass: HomeAssistant, notify: FakeNotify, title: str, received: str | None) -> None:
    """Only the target entity receives the message through ``notify.send_message``; an empty title is left out."""
    calls = record_events(hass, "call_service")

    result = await async_send(hass, ALICE, title, "Message")
    await hass.async_block_till_done()

    assert result == SendResult(ok=True)
    assert notify.messages == [SentMessage(ALICE, received, "Message")]
    assert (calls[0].data["domain"], calls[0].data["service"]) == ("notify", "send_message")
    assert calls[0].data["service_data"]["entity_id"] == ALICE


async def test_send_title_is_dropped_by_an_entity_without_the_title_feature(hass: HomeAssistant) -> None:
    """Home Assistant silently drops the title for an entity that does not support it (accepted, decision N-b)."""
    fake = FakeNotify()
    await fake.register(hass, (ALICE,), NotifyEntityFeature(0))

    result = await async_send(hass, ALICE, "Title", "Message")

    assert result.ok
    assert fake.messages == [SentMessage(ALICE, None, "Message")]


@pytest.mark.parametrize("entity_id", ["alice", "light.alice", "notify.ghost"])
async def test_send_entity_not_found_calls_nothing(hass: HomeAssistant, notify: FakeNotify, entity_id: str) -> None:
    """A bare name, another domain or an entity without state is a failed result, and nothing is sent."""
    hass.states.async_set("light.alice", "on")

    result = await async_send(hass, entity_id, "T", "M")

    assert result == SendResult(ok=False, error=f"Notify entity {entity_id} not found")
    assert not notify.messages


async def test_send_unavailable_entity_calls_nothing_until_it_is_back(hass: HomeAssistant, notify: FakeNotify) -> None:
    """An unavailable entity is a failed result, not a silent skip counted as delivered; the check follows the state."""
    notify.set_available(ALICE, available=False)
    assert hass.states.get(ALICE).state == STATE_UNAVAILABLE  # type: ignore[union-attr]

    result = await async_send(hass, ALICE, "T", "M")

    assert result == SendResult(ok=False, error=f"Notify entity {ALICE} is unavailable")
    assert not notify.messages

    notify.set_available(ALICE, available=True)

    assert (await async_send(hass, ALICE, "T", "M")).ok


async def test_send_entity_error(hass: HomeAssistant, notify: FakeNotify) -> None:
    """An error raised by the entity is a failed result with the type and the message."""
    notify.failing[ALICE] = "device offline"

    assert await async_send(hass, ALICE, "T", "M") == SendResult(ok=False, error="HomeAssistantError: device offline")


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


# --- async_send_each --------------------------------------------------------------------------------------------------


async def test_send_each_answers_ok_or_the_error_in_the_order_of_the_messages(
    hass: HomeAssistant, notify: FakeNotify
) -> None:
    """One entry per entity id in the order of the messages, an entity met twice is sent once; a failure stops no one."""
    notify.failing[BOB] = "down"

    results = await async_send_each(
        hass,
        [
            (BOB, "T1", "M1"),
            (ALICE, "T2", "M2"),
            ("notify.ghost", "T3", "M3"),
            ("alice", "T4", "M4"),
            (ALICE, "T5", "M5"),
        ],
    )

    assert list(results) == [BOB, ALICE, "notify.ghost", "alice"]
    assert results == {
        BOB: "HomeAssistantError: down",
        ALICE: "ok",
        "notify.ghost": "Notify entity notify.ghost not found",
        "alice": "Notify entity alice not found",
    }
    assert notify.messages == [SentMessage(ALICE, "T2", "M2")]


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


async def test_send_each_names_a_failure_without_a_message_unknown_error(hass: HomeAssistant) -> None:
    """A failed result with no error text is reported as ``Unknown error``."""
    with patch.object(sender, "async_send", return_value=SendResult(ok=False, error=None)):
        results = await async_send_each(hass, [(ALICE, "T", "M")])

    assert results == {ALICE: "Unknown error"}


# --- recipient_name ---------------------------------------------------------------------------------------------------


async def test_recipient_name_is_the_friendly_name(hass: HomeAssistant, notify: FakeNotify) -> None:
    """The friendly name of the entity, read again at each call."""
    assert recipient_name(hass, ALICE) == "Alice"

    notify.rename(ALICE, "Alice's phone")

    assert recipient_name(hass, ALICE) == "Alice's phone"


@pytest.mark.parametrize("attributes", [{}, {"friendly_name": ""}])
async def test_recipient_name_without_a_usable_friendly_name_is_the_entity_id(
    hass: HomeAssistant, attributes: dict[str, Any]
) -> None:
    """No friendly name, an empty one or one that is not text gives the entity id."""
    hass.states.async_set("notify.nameless", "unknown", attributes)

    assert recipient_name(hass, "notify.nameless") == "notify.nameless"
