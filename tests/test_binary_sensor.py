"""Tests of the send-problem binary sensor: on while a queued step or notice has failed and carries an error."""

# pylint: disable=too-many-arguments,too-many-positional-arguments

from datetime import timedelta
from typing import Any

from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant

from .ha_helpers import (
    EVENT,
    KEY,
    NOTIFY_AT,
    T_BEFORE,
    T_EARLY,
    FakeCalendar,
    FakeNotify,
    make_entry,
    prefill_store,
    setup_entry,
    setup_notifier,
)
from .helpers import at, pending

PROBLEM = "binary_sensor.family_send_problem"
LATER = at("2027-03-11 08:00:00+00:00")


def _state_with(*, step: tuple[int, str | None] | None, notice: tuple[int, str | None] | None) -> NotifierState:
    """Return a state holding a queued step and/or a queued notice, each with its attempts and last error."""
    state = NotifierState.empty()
    if step is not None:
        item = pending("o-15", -15, "notify.alice", event=EVENT, attempts=step[0], last_error=step[1])
        state.pending[item.key] = item
    if notice is not None:
        missed = MissedNotice(
            KEY,
            "o0",
            "notify.backup",
            EVENT,
            NOTIFY_AT,
            LATER,
            is_fallback=True,
            missed_by=("notify.alice",),
            attempts=notice[0],
            last_error=notice[1],
        )
        state.missed[missed.key] = missed
    return state


def _problem(hass: HomeAssistant) -> tuple[str, int]:
    """Return the state of the binary sensor and its ``failing_count`` attribute."""
    state = hass.states.get(PROBLEM)
    assert state is not None
    return state.state, state.attributes["failing_count"]


@pytest.mark.parametrize(
    ("step", "notice", "expected"),
    [
        # A step that was attempted and failed.
        ((1, "offline"), None, ("on", 1)),
        # Never attempted, or attempted without an error recorded: not a problem.
        ((0, None), None, ("off", 0)),
        # A failing notice counts as well, with the failing steps.
        ((2, "offline"), (1, "offline"), ("on", 2)),
    ],
)
async def test_state_follows_the_failing_items_of_the_store(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    step: tuple[int, str | None] | None,
    notice: tuple[int, str | None] | None,
    expected: tuple[str, int],
) -> None:
    """The binary sensor is on when a queued step or notice has attempts and an error; the count says how many."""
    prefill_store(hass_storage, _state_with(step=step, notice=notice))
    freezer.move_to(T_EARLY)

    await setup_entry(hass, make_entry({"fallback_recipients": ["notify.backup"]}))

    assert _problem(hass) == expected


async def test_turns_on_with_a_failing_send_and_off_when_it_is_delivered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A failing recipient turns the sensor on; the retry that succeeds turns it off."""
    notify.failing["notify.alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert _problem(hass) == ("on", 1)

    notify.failing.clear()
    freezer.tick(timedelta(minutes=1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert _problem(hass) == ("off", 0)
