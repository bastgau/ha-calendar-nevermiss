"""Tests of the repair of a store written by a newer version: the confirmation, the purge and its guards."""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

from typing import Any

from custom_components.calendar_nevermiss.const import DOMAIN, ISSUE_UNSUPPORTED_STORAGE, unsupported_storage_issue_id
from custom_components.calendar_nevermiss.models import NotifierState
from custom_components.calendar_nevermiss.repairs import PurgeStorageRepairFlow, async_create_fix_flow
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.repairs import ConfirmRepairFlow, repairs_flow_manager
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from .ha_helpers import CALENDAR_NAME, ENTRY_ID, FakeCalendar, FakeNotify, make_entry

KEY = storage_key(ENTRY_ID)
ISSUE_ID = unsupported_storage_issue_id(ENTRY_ID)


async def _entry_in_error(hass: HomeAssistant, hass_storage: dict[str, Any]) -> MockConfigEntry:
    """Set up an entry whose store is of version 2: it ends in error with its issue."""

    hass_storage[KEY] = {"version": 2, "minor_version": 1, "key": KEY, "data": {"pending": ["from the future"]}}
    entry = make_entry()
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    await _setup_components(hass)
    return entry


async def _setup_components(hass: HomeAssistant) -> None:
    """Set up Repairs and the integration, so that Repairs finds the fix flows of the integration."""
    assert await async_setup_component(hass, "repairs", {})
    assert await async_setup_component(hass, DOMAIN, {})


def _create_issue(hass: HomeAssistant, issue_id: str, data: dict[str, str | int | float | None] | None) -> None:
    """Open a fixable issue of the integration by hand."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_UNSUPPORTED_STORAGE,
        translation_placeholders={"title": CALENDAR_NAME, "storage_key": KEY},
        data=data,
    )


async def _confirm(hass: HomeAssistant, issue_id: str) -> Any:
    """Open the fix flow of an issue and submit its confirmation; return the form and the final result."""
    manager = repairs_flow_manager(hass)
    assert manager is not None
    form = await manager.async_init(DOMAIN, context={"issue_id": issue_id})
    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "confirm"
    return form, await manager.async_configure(form["flow_id"], {})


async def test_confirmation_form_shows_the_placeholders_of_the_issue(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """The flow opens on a confirmation that carries the title and the storage key of the issue."""
    await _entry_in_error(hass, hass_storage)
    manager = repairs_flow_manager(hass)
    assert manager is not None

    form = await manager.async_init(DOMAIN, context={"issue_id": ISSUE_ID})

    assert form["type"] is FlowResultType.FORM
    assert form["step_id"] == "confirm"
    assert form["description_placeholders"] == {"title": CALENDAR_NAME, "storage_key": KEY}
    assert KEY in hass_storage


async def test_purge_deletes_the_file_and_reloads_the_entry_with_an_empty_queue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Confirming deletes the stored file; the entry reloads, now loaded with nothing queued; the issue is gone."""
    freezer.move_to("2027-03-10 07:30:00+00:00")
    entry = await _entry_in_error(hass, hass_storage)

    _, result = await _confirm(hass, ISSUE_ID)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.state.pending == {}
    # The old file is gone: what exists now is the version 1 file the new run wrote.
    assert hass_storage.get(KEY, {}).get("version", 1) == 1
    assert "from the future" not in str(hass_storage.get(KEY))
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


@pytest.mark.parametrize(
    "data",
    [None, {}, {"entry_id": 42}, {"entry_id": None}, {"entry_id": "no_such_entry"}],
    ids=["no_data", "no_key", "not_a_string", "none", "unknown_entry"],
)
async def test_purge_of_an_entry_that_does_not_exist_aborts(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    data: dict[str, str | int | float | None] | None,
    issue_registry: ir.IssueRegistry,
) -> None:
    """With no usable entry id in the issue, or an unknown one, the flow aborts and the issue stays."""
    await _setup_components(hass)
    hass_storage[KEY] = {"version": 2, "minor_version": 1, "key": KEY, "data": {}}
    _create_issue(hass, ISSUE_ID, data)

    _, result = await _confirm(hass, ISSUE_ID)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_found"
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None
    assert KEY in hass_storage


async def test_purge_of_an_entry_of_another_integration_aborts(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """An entry id that belongs to another integration is never purged."""
    await _setup_components(hass)
    other = MockConfigEntry(domain="other_integration", entry_id="other_1")
    other.add_to_hass(hass)
    hass_storage[KEY] = {"version": 2, "minor_version": 1, "key": KEY, "data": {}}
    _create_issue(hass, ISSUE_ID, {"entry_id": "other_1"})

    _, result = await _confirm(hass, ISSUE_ID)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "entry_not_found"
    assert KEY in hass_storage


async def test_purge_of_an_entry_that_started_meanwhile_aborts_and_keeps_the_file(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A form opened earlier, confirmed once the entry runs again, must not delete the live data."""
    freezer.move_to("2027-03-10 07:30:00+00:00")
    await _setup_components(hass)
    state = NotifierState.empty()
    hass_storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": state.to_dict()}
    entry = make_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    _create_issue(hass, ISSUE_ID, {"entry_id": ENTRY_ID})

    _, result = await _confirm(hass, ISSUE_ID)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_in_error"
    assert entry.state is ConfigEntryState.LOADED
    assert hass_storage[KEY]["version"] == 1


async def test_unknown_fixable_issue_gets_a_plain_confirmation(
    hass: HomeAssistant, issue_registry: ir.IssueRegistry
) -> None:
    """Any other fixable issue of the integration gets a confirmation that only closes it."""
    await _setup_components(hass)
    _create_issue(hass, "something_else", None)

    _, result = await _confirm(hass, "something_else")

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert issue_registry.async_get_issue(DOMAIN, "something_else") is None


async def test_fix_flow_factory_picks_the_flow_by_issue_id(hass: HomeAssistant) -> None:
    """The purge flow is made for the storage issue only, with the entry id of its data when it is a string."""
    purge = await async_create_fix_flow(hass, ISSUE_ID, {"entry_id": ENTRY_ID})
    no_id = await async_create_fix_flow(hass, ISSUE_ID, {"entry_id": 3})
    other = await async_create_fix_flow(hass, "other", {"entry_id": ENTRY_ID})

    assert isinstance(purge, PurgeStorageRepairFlow)
    assert purge._entry_id == ENTRY_ID
    assert isinstance(no_id, PurgeStorageRepairFlow)
    assert no_id._entry_id is None
    assert isinstance(other, ConfirmRepairFlow)
    assert not isinstance(other, PurgeStorageRepairFlow)
