"""Tests of the send-problem binary sensor: on while a queued step or notice has failed and carries an error."""

# pylint: disable=too-many-arguments,too-many-positional-arguments

from datetime import datetime, timedelta
from typing import Any

from custom_components.calendar_nevermiss.models import MissedNotice, NotifierState, PendingItem, event_key
from freezegun.api import FrozenDateTimeFactory
import pytest

from homeassistant.core import HomeAssistant

from .ha_helpers import EVENT, FakeCalendar, FakeNotify, make_entry, prefill_store, setup_entry, setup_notifier
from .helpers import CALENDAR

KEY = event_key(CALENDAR, EVENT)
PROBLEM = "binary_sensor.family_send_problem"
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
NOTIFY_AT = datetime.fromisoformat("2027-03-10 07:45:00+00:00")
EXPIRE_AT = datetime.fromisoformat("2027-03-10 08:15:00+00:00")
LATER = datetime.fromisoformat("2027-03-11 08:00:00+00:00")


def _state_with(*, step: tuple[int, str | None] | None, notice: tuple[int, str | None] | None) -> NotifierState:
    """Return a state holding a queued step and/or a queued notice, each with its attempts and last error."""
    state = NotifierState.empty()
    if step is not None:
        item = PendingItem(
            KEY, "o-15", "alice", NOTIFY_AT, EXPIRE_AT, EVENT, NOTIFY_AT, attempts=step[0], last_error=step[1]
        )
        state.pending[item.key] = item
    if notice is not None:
        missed = MissedNotice(
            KEY,
            "o0",
            "backup",
            EVENT,
            NOTIFY_AT,
            LATER,
            is_fallback=True,
            missed_by=("alice",),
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


async def test_no_problem_when_nothing_is_queued(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A notifier with nothing failing is off, with a count of zero, and is a problem-class sensor."""
    await setup_notifier(hass, freezer, T_EARLY)

    state = hass.states.get(PROBLEM)
    assert state is not None
    assert (state.state, state.attributes["failing_count"]) == ("off", 0)
    assert state.attributes["device_class"] == "problem"


@pytest.mark.parametrize(
    ("step", "notice", "expected"),
    [
        # A step that was attempted and failed.
        ((1, "offline"), None, ("on", 1)),
        # Never attempted, or attempted without an error recorded: not a problem.
        ((0, None), None, ("off", 0)),
        ((0, "stale"), None, ("off", 0)),
        ((1, None), None, ("off", 0)),
        # A failing notice counts as well, with the failing steps.
        (None, (3, "offline"), ("on", 1)),
        ((2, "offline"), (1, "offline"), ("on", 2)),
        ((0, None), (1, "offline"), ("on", 1)),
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

    await setup_entry(hass, make_entry({"fallback_recipients": ["backup"]}))

    assert _problem(hass) == expected


async def test_turns_on_with_a_failing_send_and_off_when_it_is_delivered(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A failing recipient turns the sensor on; the retry that succeeds turns it off."""
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert _problem(hass) == ("on", 1)

    notify.failing.clear()
    freezer.tick(timedelta(minutes=1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert _problem(hass) == ("off", 0)


async def test_failing_count_counts_every_failing_recipient(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Two recipients that both fail make two failing items; the one that works does not count."""
    notify.failing["alice"] = "offline"
    notify.failing["bob"] = "offline"

    await setup_notifier(hass, freezer, T_BEFORE, {"recipients": ["alice", "bob", "carol"]})

    assert _problem(hass) == ("on", 2)
