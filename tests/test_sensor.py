"""Tests of the sensors: the queue, the last error and the last success, and of what every entity shares.

The state comes from a store filled beforehand (as a previous run would have left it) or from real passes against the
fake calendar and the fake notify services.
"""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss.const import ATTR_ITEMS_MAX, DOMAIN, STATE_MAX_LEN
from custom_components.calendar_nevermiss.models import ErrorInfo, NotifierState, PendingItem, SuccessInfo, event_key
from custom_components.calendar_nevermiss.sensor import NeverMissSensor
from freezegun.api import FrozenDateTimeFactory

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .ha_helpers import (
    ENTRY_ID,
    EVENT,
    FakeCalendar,
    FakeNotify,
    make_entry,
    prefill_store,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR, TZ, make_event

KEY = event_key(CALENDAR, EVENT)
PENDING = "sensor.family_pending_reminders"
LAST_ERROR = "sensor.family_last_error"
LAST_SUCCESS = "sensor.family_last_reminder_sent"
SEND_PROBLEM = "binary_sensor.family_send_problem"
ALL_ENTITIES = (PENDING, LAST_ERROR, LAST_SUCCESS, SEND_PROBLEM)

# The event starts at 08:00 UTC; o-15 is due at 07:45 and o0 at 08:00.
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
NOTIFY_AT = datetime.fromisoformat("2027-03-10 07:45:00+00:00")
EXPIRE_AT = datetime.fromisoformat("2027-03-10 08:15:00+00:00")
SENT_AT = datetime.fromisoformat("2027-03-09 18:00:00+00:00")
FAILED_AT = datetime.fromisoformat("2027-03-09 19:00:00+00:00")

ONLY_EARLY_STEP: dict[str, Any] = {
    "reminders": [{"offset": -15, "text": "before {event_name}"}],
    "missed_enabled": False,
}


def _registered(registry: er.EntityRegistry, entity_id: str) -> er.RegistryEntry:
    """Return the registry entry of an entity that must exist."""
    entry = registry.async_get(entity_id)
    assert entry is not None
    return entry


def _states(hass: HomeAssistant) -> list[str]:
    """Return the state of the four entities, in the order of ``ALL_ENTITIES``."""
    states = [hass.states.get(entity_id) for entity_id in ALL_ENTITIES]
    assert None not in states
    return [state.state for state in states if state is not None]


def _stored_state(*, attempts: int = 0, error: str | None = None, with_success: bool = False) -> NotifierState:
    """Return a state with the ``o-15`` step of the event queued, as the store would hold it."""
    state = NotifierState.empty()
    item = PendingItem(
        KEY,
        "o-15",
        "alice",
        NOTIFY_AT,
        EXPIRE_AT,
        EVENT,
        NOTIFY_AT,
        attempts=attempts,
        last_error=error,
        last_attempt_at=FAILED_AT if attempts else None,
    )
    state.pending[item.key] = item
    if error is not None:
        state.last_error = ErrorInfo(FAILED_AT, "alice", "o-15", KEY, "Meeting", error)
    if with_success:
        state.last_success = SuccessInfo(SENT_AT, "bob", "o0", "other-key", "Dentist")
    return state


async def test_sensors_read_a_prefilled_store(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A queued step, a last error and a last success from the store show in the three sensors."""
    prefill_store(hass_storage, _stored_state(attempts=2, error="offline", with_success=True))
    freezer.move_to(T_EARLY)

    await setup_entry(hass, make_entry())

    pending = hass.states.get(PENDING)
    assert pending is not None
    assert pending.state == "1"
    assert pending.attributes["missed_count"] == 0
    assert pending.attributes["items"] == [
        {
            "event_name": "Meeting",
            "event_key": KEY,
            "step_id": "o-15",
            "recipient": "alice",
            "attempts": 2,
            "notify_at": "2027-03-10T07:45:00+00:00",
            "expire_at": "2027-03-10T08:15:00+00:00",
        }
    ]
    assert pending.attributes["state_class"] == "measurement"
    error = hass.states.get(LAST_ERROR)
    assert error is not None
    assert error.state == "offline"
    assert dict(error.attributes) == {
        "friendly_name": "Family Last error",
        "at": "2027-03-09T19:00:00+00:00",
        "recipient": "alice",
        "step_id": "o-15",
        "event_key": KEY,
        "event_name": "Meeting",
    }
    success = hass.states.get(LAST_SUCCESS)
    assert success is not None
    assert success.state == "2027-03-09T18:00:00+00:00"
    assert success.attributes["device_class"] == "timestamp"
    assert success.attributes["recipient"] == "bob"
    assert success.attributes["step_id"] == "o0"
    assert success.attributes["event_key"] == "other-key"
    assert success.attributes["event_name"] == "Dentist"


async def test_sensors_of_an_idle_notifier(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With nothing sent and nothing failed, the last error and last success are unknown and have no attributes."""
    calendar.events = []

    await setup_notifier(hass, freezer, T_EARLY)

    pending = hass.states.get(PENDING)
    assert pending is not None
    assert pending.state == "0"
    assert pending.attributes["items"] == []
    assert pending.attributes["missed_count"] == 0
    error = hass.states.get(LAST_ERROR)
    assert error is not None
    assert error.state == STATE_UNKNOWN
    assert set(error.attributes) == {"friendly_name"}
    success = hass.states.get(LAST_SUCCESS)
    assert success is not None
    assert success.state == STATE_UNKNOWN
    assert set(success.attributes) == {"friendly_name", "device_class"}


async def test_last_error_state_is_cut_to_the_length_of_a_state(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A stored message longer than 255 characters is cut in the state, not in the store."""
    message = "x" * (STATE_MAX_LEN + 100)
    prefill_store(hass_storage, _stored_state(attempts=1, error=message))
    freezer.move_to(T_EARLY)

    coordinator = await setup_entry(hass, make_entry())

    error = hass.states.get(LAST_ERROR)
    assert error is not None
    assert error.state == message[:STATE_MAX_LEN]
    assert len(error.state) == STATE_MAX_LEN
    assert coordinator.state.last_error is not None
    assert coordinator.state.last_error.message == message


async def test_pending_items_are_capped_and_sorted_by_notify_at(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With 25 queued steps, the count is 25 and ``items`` lists the 20 that are due first, in order."""
    notify.failing["alice"] = "offline"
    starts = [datetime(2027, 3, 10, 9, 0, tzinfo=TZ) + timedelta(minutes=minute) for minute in range(25)]
    calendar.events = [make_event(start, summary=f"Event {number:02d}") for number, start in enumerate(starts)][::-1]

    await setup_notifier(hass, freezer, "2027-03-10 08:10:00+00:00", ONLY_EARLY_STEP)

    pending = hass.states.get(PENDING)
    assert pending is not None
    assert pending.state == "25"
    items = pending.attributes["items"]
    assert len(items) == ATTR_ITEMS_MAX
    assert [item["event_name"] for item in items] == [f"Event {number:02d}" for number in range(ATTR_ITEMS_MAX)]
    notify_at = [item["notify_at"] for item in items]
    assert notify_at == sorted(notify_at)


async def test_sensors_follow_a_delivery_and_a_failure(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A failed send fills the last error and keeps the step queued; the delivery that follows fills the last success."""
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    error = hass.states.get(LAST_ERROR)
    assert error is not None
    assert error.state == "HomeAssistantError: offline"
    assert error.attributes["recipient"] == "alice"
    assert error.attributes["event_name"] == "Meeting"
    pending = hass.states.get(PENDING)
    assert pending is not None
    assert (pending.state, pending.attributes["items"][0]["attempts"]) == ("1", 1)
    success = hass.states.get(LAST_SUCCESS)
    assert success is not None
    assert success.state == STATE_UNKNOWN

    notify.failing.clear()
    freezer.tick(timedelta(minutes=1))
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    pending = hass.states.get(PENDING)
    assert pending is not None
    assert pending.state == "0"
    success = hass.states.get(LAST_SUCCESS)
    assert success is not None
    assert success.state == "2027-03-10T07:51:00+00:00"
    assert success.attributes["step_id"] == "o-15"
    assert success.attributes["recipient"] == "alice"


async def test_entity_categories(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Only the last-error sensor is a diagnostic entity."""
    await setup_notifier(hass, freezer, T_EARLY)
    registry = er.async_get(hass)

    categories = {entity_id: _registered(registry, entity_id).entity_category for entity_id in ALL_ENTITIES}

    assert categories == {
        PENDING: None,
        LAST_ERROR: EntityCategory.DIAGNOSTIC,
        LAST_SUCCESS: None,
        SEND_PROBLEM: None,
    }


def test_items_are_kept_out_of_the_history() -> None:
    """The list of queued steps changes every pass: it is declared as an unrecorded attribute."""
    assert "items" in NeverMissSensor._unrecorded_attributes


async def test_unique_ids_and_one_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The four entities have the documented unique ids and share one service device named like the entry."""
    entry, _ = await setup_notifier(hass, freezer, T_EARLY)
    registry = er.async_get(hass)

    unique_ids = {entity_id: _registered(registry, entity_id).unique_id for entity_id in ALL_ENTITIES}

    assert unique_ids == {
        PENDING: f"{ENTRY_ID}_pending",
        LAST_ERROR: f"{ENTRY_ID}_last_error",
        LAST_SUCCESS: f"{ENTRY_ID}_last_success",
        SEND_PROBLEM: f"{ENTRY_ID}_send_problem",
    }
    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), ENTRY_ID)
    assert device.identifiers == {(DOMAIN, ENTRY_ID)}
    assert device.entry_type is dr.DeviceEntryType.SERVICE
    assert device.name == entry.title
    entities = er.async_entries_for_device(registry, device.id)
    assert {entity.entity_id for entity in entities} == set(ALL_ENTITIES)


async def test_entities_are_unavailable_when_the_pass_fails_then_recover(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An unexpected error in a pass makes every entity unavailable; the next good pass brings them back."""
    _, coordinator = await setup_notifier(hass, freezer, T_EARLY)
    assert STATE_UNAVAILABLE not in _states(hass)

    with patch("custom_components.calendar_nevermiss.coordinator.read_window", side_effect=RuntimeError("boom")):
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    assert not coordinator.last_update_success
    assert _states(hass) == [STATE_UNAVAILABLE] * 4

    await coordinator.async_refresh()
    await hass.async_block_till_done()

    assert coordinator.last_update_success
    assert STATE_UNAVAILABLE not in _states(hass)


async def test_entities_are_refreshed_after_clear_queue(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Clearing the queue updates the entities at once, without waiting for a pass."""
    notify.failing["alice"] = "offline"
    _, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    pending = hass.states.get(PENDING)
    problem = hass.states.get(SEND_PROBLEM)
    assert pending is not None
    assert problem is not None
    assert (pending.state, problem.state) == ("1", "on")
    calls = calendar.calls

    await coordinator.async_clear_queue()
    await hass.async_block_till_done()

    pending = hass.states.get(PENDING)
    problem = hass.states.get(SEND_PROBLEM)
    assert pending is not None
    assert problem is not None
    assert (pending.state, pending.attributes["items"], problem.state) == ("0", [], "off")
    assert calendar.calls == calls
