"""Tests of the setup, unload and removal of a notifier, and of the issue of a store written by a newer version."""

# pylint: disable=protected-access,too-many-arguments,too-many-positional-arguments

from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from custom_components.calendar_nevermiss import async_remove_entry
from custom_components.calendar_nevermiss.const import (
    DOMAIN,
    ISSUE_UNSUPPORTED_STORAGE,
    Outcome,
    unsupported_storage_issue_id,
)
from custom_components.calendar_nevermiss.models import LedgerEntry, MissedNotice, NotifierState, PendingItem, event_key
from custom_components.calendar_nevermiss.store import storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_time_changed

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, UnsupportedStorageVersionError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from .ha_helpers import (
    CALENDAR_NAME,
    ENTRY_ID,
    EVENT,
    FakeCalendar,
    FakeNotify,
    advance,
    make_entry,
    prefill_store,
    setup_entry,
    setup_notifier,
)
from .helpers import CALENDAR

COMPONENT = Path(__file__).parent.parent / "custom_components" / DOMAIN
KEY = storage_key(ENTRY_ID)
EVENT_KEY = event_key(CALENDAR, EVENT)
ISSUE_ID = unsupported_storage_issue_id(ENTRY_ID)
T_EARLY = "2027-03-10 07:30:00+00:00"
T_BEFORE = "2027-03-10 07:50:00+00:00"
LOGGER = "custom_components.calendar_nevermiss"


def _common(language: str) -> dict[str, str]:
    """Return the default texts of a language, from its translation file."""

    return json.loads((COMPONENT / "translations" / f"{language}.json").read_text(encoding="utf-8"))["common"]


def _newer_store(hass_storage: dict[str, Any], version: int, minor_version: int) -> None:
    """Write a store file with the given schema version."""
    hass_storage[KEY] = {
        "version": version,
        "minor_version": minor_version,
        "key": KEY,
        "data": NotifierState.empty().to_dict(),
    }


async def test_setup_unload_and_remove_an_entry(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The entry loads with its coordinator, saves its state when unloaded and leaves no file when removed."""
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)
    assert entry.state is ConfigEntryState.LOADED
    assert coordinator.config.calendar_entity_id == CALENDAR

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.NOT_LOADED
    stored = hass_storage[KEY]["data"]
    assert stored["meta"]["last_scan_at"] == "2027-03-10T07:50:00+00:00"
    assert [item["step_id"] for item in stored["ledger"]] == ["o-15"]
    calls = calendar.calls
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")
    assert calendar.calls == calls

    assert await hass.config_entries.async_remove(entry.entry_id)

    assert KEY not in hass_storage


async def test_removal_of_a_loaded_entry_is_not_undone_by_a_delayed_write(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """A write still pending when the entry goes is cancelled: the file stays deleted."""
    notify.failing["alice"] = "offline"
    entry, _ = await setup_notifier(hass, freezer, T_BEFORE)
    await advance(hass, freezer, "2027-03-10 07:51:00+00:00")

    assert await hass.config_entries.async_remove(entry.entry_id)
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert KEY not in hass_storage


async def test_remove_entry_still_loaded_saves_then_deletes_the_file(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """Called while the coordinator is still there (a failed unload), the removal stops it and deletes the file."""
    notify.failing["alice"] = "offline"
    entry, coordinator = await setup_notifier(hass, freezer, T_BEFORE)

    await async_remove_entry(hass, entry)

    assert KEY not in hass_storage
    freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert KEY not in hass_storage
    calls = calendar.calls
    await coordinator.async_refresh()
    assert calendar.calls == calls


async def test_failed_unload_keeps_the_loop_running(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """When the platforms cannot be unloaded the coordinator is not stopped."""
    entry, coordinator = await setup_notifier(hass, freezer, "2027-03-10 07:30:30+00:00")

    with patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)):
        assert not await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.FAILED_UNLOAD
    await advance(hass, freezer, "2027-03-10 07:31:00+00:00")
    assert calendar.calls == 2
    assert not coordinator._stopping
    await coordinator.async_shutdown_save()


async def test_reload_keeps_the_queue(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """A reload (an options change reloads) hands the queue to the new coordinator, with its attempts."""
    notify.failing["alice"] = "offline"
    entry, first = await setup_notifier(hass, freezer, T_BEFORE)
    (key,) = first.state.pending
    assert first.state.pending[key].attempts == 1

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    second = entry.runtime_data
    assert second is not first
    assert list(second.state.pending) == [key]
    assert second.state.pending[key].attempts == 2


async def test_default_texts_follow_the_language_but_stored_texts_stay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, calendar: FakeCalendar, notify: FakeNotify
) -> None:
    """An entry that stores no text follows the language of Home Assistant after a reload; a stored text stays."""
    freezer.move_to(T_EARLY)
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=CALENDAR_NAME,
        data={"calendar_entity": CALENDAR},
        options={"recipients": ["alice"], "past_text": "my own past text"},
        unique_id=CALENDAR,
        entry_id=ENTRY_ID,
    )
    coordinator = await setup_entry(hass, entry)
    assert coordinator.config.reminders[0].text == _common("en")["default_reminder_before"]
    assert coordinator.config.ongoing_text == _common("en")["default_ongoing"]

    hass.config.language = "fr"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)

    config = entry.runtime_data.config
    assert config.reminders[0].text == _common("fr")["default_reminder_before"]
    assert config.reminders[1].text == _common("fr")["default_reminder_start"]
    assert config.ongoing_text == _common("fr")["default_ongoing"]
    assert config.missed_text == _common("fr")["default_missed"]
    assert config.past_text == "my own past text"


async def test_setup_drops_what_the_configuration_no_longer_allows(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Queued items of a recipient that was removed are dropped when the entry loads, and the count is logged."""
    caplog.set_level(logging.INFO, logger=LOGGER)
    state = NotifierState.empty()
    start = EVENT.start
    item = PendingItem(EVENT_KEY, "o-15", "gone", start, start + timedelta(hours=1), EVENT, start)
    notice = MissedNotice(EVENT_KEY, "o0", "gone", EVENT, start, start + timedelta(hours=24), is_fallback=False)
    kept = PendingItem(EVENT_KEY, "o-15", "alice", start, start + timedelta(hours=1), EVENT, start)
    for queued in (item, kept):
        state.pending[queued.key] = queued
    state.missed[notice.key] = notice
    prefill_store(hass_storage, state)
    freezer.move_to(T_EARLY)

    coordinator = await setup_entry(hass, make_entry())

    assert "Dropped 2 queued item(s) that the configuration no longer allows" in caplog.text
    assert list(coordinator.state.pending) == [kept.key]
    assert not coordinator.state.missed


async def test_nothing_dropped_logs_nothing(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A setup that drops nothing does not log the drop."""
    caplog.set_level(logging.INFO, logger=LOGGER)

    await setup_notifier(hass, freezer, T_EARLY)

    assert "Dropped" not in caplog.text


async def test_store_of_a_newer_major_version_stops_the_setup_with_an_issue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A major version 2 file puts the entry in error, keeps the file and opens a fixable issue about it."""
    _newer_store(hass_storage, version=2, minor_version=1)
    freezer.move_to(T_BEFORE)
    entry = make_entry()
    entry.add_to_hass(hass)

    assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.error_reason_translation_key == "unsupported_storage_version"
    assert entry.error_reason_translation_placeholders == {"storage_key": KEY}
    assert hass_storage[KEY]["version"] == 2
    assert calendar.calls == 0
    issue = issue_registry.async_get_issue(DOMAIN, ISSUE_ID)
    assert issue is not None
    assert issue.is_fixable is True
    assert issue.is_persistent is False
    assert issue.severity is ir.IssueSeverity.ERROR
    assert issue.translation_key == ISSUE_UNSUPPORTED_STORAGE
    assert issue.translation_placeholders == {"title": CALENDAR_NAME, "storage_key": KEY}
    assert issue.data == {"entry_id": ENTRY_ID}
    assert issue.config_entry_id == ENTRY_ID


@pytest.mark.parametrize(
    ("error", "state", "translation_key", "issue_opened"),
    [
        (HomeAssistantError("cannot read"), ConfigEntryState.SETUP_RETRY, "storage_unreadable", False),
        (OSError("input/output error"), ConfigEntryState.SETUP_RETRY, "storage_unreadable", False),
        (
            UnsupportedStorageVersionError(KEY, 2, 1),
            ConfigEntryState.SETUP_ERROR,
            "unsupported_storage_version",
            True,
        ),
    ],
    ids=["home_assistant_error", "os_error", "unsupported_version"],
)
async def test_unreadable_store_retries_the_setup_but_a_newer_one_is_an_error(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
    error: Exception,
    state: ConfigEntryState,
    translation_key: str,
    issue_opened: bool,
) -> None:
    """A file that cannot be read now is retried (an empty queue would repeat what it records); a newer one is an error."""
    freezer.move_to(T_BEFORE)
    entry = make_entry()
    entry.add_to_hass(hass)

    with patch("custom_components.calendar_nevermiss.store._VersionedStore.async_load", side_effect=error):
        assert not await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is state
    assert entry.error_reason_translation_key == translation_key
    assert entry.error_reason_translation_placeholders == {"storage_key": KEY}
    assert calendar.calls == 0
    assert (issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None) is issue_opened


async def test_setup_retried_after_an_unreadable_store_starts_normally(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
) -> None:
    """The retry that follows an unreadable file loads it, and what it records as sent is not sent again."""
    state = NotifierState.empty()
    state.ledger[(EVENT_KEY, "o-15", "alice")] = LedgerEntry(
        EVENT_KEY,
        "o-15",
        "alice",
        Outcome.SENT,
        datetime.fromisoformat(T_BEFORE),
        datetime.fromisoformat(T_BEFORE) + timedelta(days=8),
    )
    prefill_store(hass_storage, state)
    freezer.move_to(T_BEFORE)
    entry = make_entry()
    entry.add_to_hass(hass)

    with patch("custom_components.calendar_nevermiss.store._VersionedStore.async_load", side_effect=OSError("busy")):
        assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY

    freezer.tick(timedelta(minutes=1))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=2))
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.state is ConfigEntryState.LOADED
    assert not notify.messages


async def test_store_of_a_newer_minor_version_loads_without_issue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A file with a newer minor version is read as it is: the entry loads and no issue is opened."""
    _newer_store(hass_storage, version=1, minor_version=2)
    freezer.move_to(T_BEFORE)
    entry = make_entry()

    await setup_entry(hass, entry)

    assert entry.state is ConfigEntryState.LOADED
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


async def test_successful_setup_deletes_a_stale_issue(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
) -> None:
    """An issue left from an earlier failed start is deleted when the entry loads."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        ISSUE_ID,
        is_fixable=True,
        severity=ir.IssueSeverity.ERROR,
        translation_key=ISSUE_UNSUPPORTED_STORAGE,
    )
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None

    entry, _ = await setup_notifier(hass, freezer, T_EARLY)

    assert entry.state is ConfigEntryState.LOADED
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None


async def test_removing_an_entry_in_error_deletes_its_file_and_issue(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    calendar: FakeCalendar,
    notify: FakeNotify,
    issue_registry: ir.IssueRegistry,
) -> None:
    """An entry that never started has no coordinator: removing it still deletes the file and the issue."""
    _newer_store(hass_storage, version=2, minor_version=1)
    entry = make_entry()
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is not None

    assert await hass.config_entries.async_remove(entry.entry_id)

    assert KEY not in hass_storage
    assert issue_registry.async_get_issue(DOMAIN, ISSUE_ID) is None
