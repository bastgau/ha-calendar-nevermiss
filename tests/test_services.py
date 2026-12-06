"""Tests of the four actions: the lookup of the notifier, the effect of each action and its answer."""

# pylint: disable=too-many-arguments,too-many-positional-arguments

from datetime import datetime
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss.const import (
    DOMAIN,
    SERVICE_CLEAR_QUEUE,
    SERVICE_RESEND,
    SERVICE_RUN_NOW,
    SERVICE_TEST_NOTIFICATION,
    Outcome,
)
from custom_components.calendar_nevermiss.coordinator import NeverMissCoordinator
from custom_components.calendar_nevermiss.models import event_key
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import probatio
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.core import HomeAssistant, ServiceResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component

from .ha_helpers import (
    ENTRY_ID,
    EVENT,
    FakeCalendar,
    FakeNotify,
    SentMessage,
    advance,
    run_minutes,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
KEY = event_key(CALENDAR, EVENT)
OTHER_CALENDAR = "calendar.other"
OTHER_ENTRY_ID = "notifier_2"

T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
T_START = "2027-03-10 08:00:30+00:00"

# The actions that take the id of a notifier, with the other fields they need.
ENTRY_ACTIONS = [
    (SERVICE_RUN_NOW, {}),
    (SERVICE_RESEND, {"event_key": KEY, "step_id": "o-15"}),
    (SERVICE_CLEAR_QUEUE, {}),
    (SERVICE_TEST_NOTIFICATION, {}),
]


def _common(language: str) -> dict[str, str]:
    """Return the default texts of a language, from its translation file."""
    return json.loads((COMPONENT / "translations" / f"{language}.json").read_text(encoding="utf-8"))["common"]


async def _call(hass: HomeAssistant, action: str, data: dict[str, Any], *, response: bool = False) -> ServiceResponse:
    """Call an action of the integration and wait for it."""
    return await hass.services.async_call(DOMAIN, action, data, blocking=True, return_response=response)


def _other_entry() -> MockConfigEntry:
    """Return a second notifier, on another calendar."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Work",
        data={"calendar_entity": OTHER_CALENDAR},
        options={"recipients": ["bob"]},
        unique_id=OTHER_CALENDAR,
        entry_id=OTHER_ENTRY_ID,
    )


async def _run_to_missed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> NeverMissCoordinator:
    """Run until the start step expires undelivered, which queues a notice to the fallback recipient."""
    options = {"expiry_hours": 0.1, "fallback_recipients": ["backup"]}
    _, coordinator = await setup_notifier(hass, freezer, T_START, options)
    await run_minutes(hass, freezer, datetime.fromisoformat("2027-03-10 08:01:00+00:00"), 6)
    return coordinator


# --- the lookup of the notifier ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(("action", "extra"), ENTRY_ACTIONS)
@pytest.mark.parametrize("entry_id", ["does_not_exist", "foreign_entry"])
async def test_unknown_entry_or_entry_of_another_domain_is_not_found(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    action: str,
    extra: dict[str, Any],
    entry_id: str,
) -> None:
    """An id that is no entry, or the entry of another integration, raises ``entry_not_found`` naming the id."""
    foreign = MockConfigEntry(domain="other_domain", entry_id="foreign_entry")
    foreign.add_to_hass(hass)
    await setup_notifier(hass, freezer, T_EARLY)

    with pytest.raises(ServiceValidationError) as raised:
        await _call(hass, action, {"config_entry_id": entry_id, **extra})

    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "entry_not_found"
    assert raised.value.translation_placeholders == {"entry_id": entry_id}
    assert str(raised.value) == f"No Calendar NeverMiss notifier has the id {entry_id}"


@pytest.mark.parametrize(("action", "extra"), ENTRY_ACTIONS)
async def test_unloaded_entry_is_not_loaded(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    action: str,
    extra: dict[str, Any],
) -> None:
    """An entry that is set aside raises ``entry_not_loaded`` naming the notifier by its title."""
    entry, _ = await setup_notifier(hass, freezer, T_EARLY)
    assert await hass.config_entries.async_unload(entry.entry_id)

    with pytest.raises(ServiceValidationError) as raised:
        await _call(hass, action, {"config_entry_id": entry.entry_id, **extra})

    assert raised.value.translation_domain == DOMAIN
    assert raised.value.translation_key == "entry_not_loaded"
    assert raised.value.translation_placeholders == {"title": entry.title}
    assert str(raised.value) == f'The notifier "{entry.title}" is not loaded'


async def test_actions_exist_without_any_entry(hass: HomeAssistant) -> None:
    """The actions are registered by the setup of the integration, before any notifier exists."""
    assert await async_setup_component(hass, DOMAIN, {})

    for action in (SERVICE_RUN_NOW, SERVICE_RESEND, SERVICE_CLEAR_QUEUE, SERVICE_TEST_NOTIFICATION):
        assert hass.services.has_service(DOMAIN, action)
    await _call(hass, SERVICE_RUN_NOW, {})


@pytest.mark.parametrize(
    ("action", "data"),
    [
        (SERVICE_RESEND, {"config_entry_id": ENTRY_ID, "step_id": "o-15"}),
        (SERVICE_RESEND, {"config_entry_id": ENTRY_ID, "event_key": KEY}),
        (SERVICE_RESEND, {"event_key": KEY, "step_id": "o-15"}),
        (SERVICE_CLEAR_QUEUE, {}),
        (SERVICE_TEST_NOTIFICATION, {}),
    ],
)
async def test_missing_required_field_is_a_schema_error(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    action: str,
    data: dict[str, Any],
) -> None:
    """A call without a required field is refused by the schema, before anything runs."""
    await setup_notifier(hass, freezer, T_BEFORE)
    sent = len(notify.messages)

    with pytest.raises(probatio.Invalid, match="required key not provided"):
        await _call(hass, action, data)

    assert len(notify.messages) == sent
    assert calendar.calls == 1


# --- run_now ----------------------------------------------------------------------------------------------------------


async def test_run_now_without_an_id_refreshes_every_loaded_entry_and_ignores_the_others(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With no id, every loaded notifier reads its calendar; an unloaded one is left alone and raises nothing."""
    await setup_notifier(hass, freezer, T_EARLY)
    second = _other_entry()
    await setup_entry(hass, second)
    assert calendar.calls == 2

    await _call(hass, SERVICE_RUN_NOW, {})

    assert calendar.calls == 4

    assert await hass.config_entries.async_unload(second.entry_id)
    await _call(hass, SERVICE_RUN_NOW, {})

    assert calendar.calls == 5


async def test_run_now_with_an_id_refreshes_only_that_notifier(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With an id, one pass runs, on that notifier alone."""
    first, first_coordinator = await setup_notifier(hass, freezer, T_EARLY)
    second_coordinator = await setup_entry(hass, _other_entry())
    assert calendar.calls == 2

    with (
        patch.object(first_coordinator, "async_refresh", wraps=first_coordinator.async_refresh) as first_refresh,
        patch.object(second_coordinator, "async_refresh", wraps=second_coordinator.async_refresh) as second_refresh,
    ):
        await _call(hass, SERVICE_RUN_NOW, {"config_entry_id": first.entry_id})

    assert (first_refresh.await_count, second_refresh.await_count) == (1, 0)
    assert calendar.calls == 3


# --- resend -----------------------------------------------------------------------------------------------------------


async def test_resend_with_nothing_recorded_raises_nothing_to_resend(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A step that was never handled, or a recipient it was never sent to, has nothing to resend."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE)

    for data in (
        {"event_key": "unknown", "step_id": "o-15"},
        {"event_key": KEY, "step_id": "o-99"},
        {"event_key": KEY, "step_id": "o-15", "recipient": "carol"},
    ):
        with pytest.raises(ServiceValidationError) as raised:
            await _call(hass, SERVICE_RESEND, {"config_entry_id": entry.entry_id, **data})
        assert raised.value.translation_domain == DOMAIN
        assert raised.value.translation_key == "nothing_to_resend"

    assert calendar.calls == 1
    assert len(notify.to("alice")) == 1


async def test_resend_sends_a_step_that_is_still_due_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Without a recipient, the step is sent again to everyone it had reached."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE, {"recipients": ["alice", "bob"]})

    await _call(hass, SERVICE_RESEND, {"config_entry_id": entry.entry_id, "event_key": KEY, "step_id": "o-15"})

    assert [message.message for message in notify.to("alice")] == ["before Meeting"] * 2
    assert [message.message for message in notify.to("bob")] == ["before Meeting"] * 2


async def test_resend_with_a_recipient_only_forgets_that_recipient(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """With ``recipient``, the other recipients keep their record and are not sent the step a second time."""
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE, {"recipients": ["alice", "bob"]})

    await _call(
        hass,
        SERVICE_RESEND,
        {"config_entry_id": entry.entry_id, "event_key": KEY, "step_id": "o-15", "recipient": "alice"},
    )

    assert len(notify.to("alice")) == 2
    assert len(notify.to("bob")) == 1
    assert (KEY, "o-15", "bob") in coordinator.state.ledger


async def test_resend_of_a_step_that_is_over_sends_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The record of a step that has expired is removed, but a step that is no longer due is not replayed."""
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE)
    await advance(hass, freezer, "2027-03-10 08:20:00+00:00")
    sent = len(notify.messages)

    await _call(hass, SERVICE_RESEND, {"config_entry_id": entry.entry_id, "event_key": KEY, "step_id": "o-15"})

    assert len(notify.messages) == sent


# --- clear_queue ------------------------------------------------------------------------------------------------------


async def test_clear_queue_dismisses_the_steps_and_nothing_returns(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The queued step is recorded as dismissed and written at once; the next pass does not send it."""
    notify.failing["alice"] = "offline"
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert len(coordinator.state.pending) == 1

    assert await _call(hass, SERVICE_CLEAR_QUEUE, {"config_entry_id": entry.entry_id}) is None

    assert not coordinator.state.pending
    assert coordinator.state.ledger[(KEY, "o-15", "alice")].outcome is Outcome.DISMISSED
    stored = hass_storage[storage_key(ENTRY_ID)]["data"]
    assert stored["pending"] == []
    assert {item["outcome"] for item in stored["ledger"] if item["step_id"] == "o-15"} == {"dismissed"}

    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    await _call(hass, SERVICE_RUN_NOW, {})

    assert not notify.messages
    assert not coordinator.state.pending


async def test_clear_queue_clears_the_missed_notices(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A "missed" notice that waits to be sent is dropped with the steps, and is not sent afterwards."""
    notify.failing["backup"] = "offline"
    notify.failing["alice"] = "offline"
    coordinator = await _run_to_missed(hass, freezer)
    assert coordinator.state.missed

    await _call(hass, SERVICE_CLEAR_QUEUE, {"config_entry_id": coordinator.config_entry.entry_id})

    assert not coordinator.state.missed
    assert not coordinator.state.pending
    notify.failing.clear()
    await advance(hass, freezer, "2027-03-10 08:08:00+00:00")
    assert not notify.messages


# --- test_notification ------------------------------------------------------------------------------------------------


async def test_test_notification_answers_one_result_per_recipient_and_fallback(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """The answer holds one entry per service; a service in both lists is notified and listed once."""
    entry, _ = await setup_notifier(
        hass, freezer, T_EARLY, {"recipients": ["alice", "bob"], "fallback_recipients": ["backup", "bob"]}
    )

    response = await _call(hass, SERVICE_TEST_NOTIFICATION, {"config_entry_id": entry.entry_id}, response=True)

    assert response == {"results": {"alice": "ok", "bob": "ok", "backup": "ok"}}
    assert len(notify.to("alice")) == len(notify.to("bob")) == len(notify.to("backup")) == 1


@pytest.mark.parametrize("language", ["en", "fr"])
async def test_test_notification_uses_the_text_of_the_language_of_home_assistant(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    language: str,
) -> None:
    """The title and the message come from the translation files, with the name of the calendar filled in."""
    hass.config.language = language
    entry, _ = await setup_notifier(hass, freezer, T_EARLY)
    texts = _common(language)

    await _call(hass, SERVICE_TEST_NOTIFICATION, {"config_entry_id": entry.entry_id}, response=True)

    assert notify.to("alice") == [
        SentMessage(
            "alice",
            texts["test_notification_title"],
            texts["test_notification_message"].replace("{calendar_name}", "Family"),
        )
    ]
    assert "{" not in notify.to("alice")[0].message


async def test_test_notification_reports_the_error_of_a_failing_recipient(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A recipient that fails is answered with its error, and does not stop the others."""
    notify.failing["bob"] = "bob is down"
    entry, _ = await setup_notifier(hass, freezer, T_EARLY, {"recipients": ["alice", "bob", "ghost"]})

    response = await _call(hass, SERVICE_TEST_NOTIFICATION, {"config_entry_id": entry.entry_id}, response=True)

    assert response == {
        "results": {
            "alice": "ok",
            "bob": "HomeAssistantError: bob is down",
            "ghost": "Service notify.ghost not found",
        }
    }
    assert len(notify.to("alice")) == 1


async def test_test_notification_works_without_asking_for_the_response(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """Called without ``return_response``, the action still sends the messages and answers nothing."""
    entry, coordinator = await setup_notifier(hass, freezer, T_EARLY)

    assert await _call(hass, SERVICE_TEST_NOTIFICATION, {"config_entry_id": entry.entry_id}) is None

    assert len(notify.to("alice")) == 1
    assert not coordinator.state.pending
    assert not coordinator.state.ledger
