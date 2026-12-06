"""Tests of the persistence of the notifier state, through the ``hass_storage`` fixture."""

# pylint: disable=protected-access

from datetime import UTC, datetime, timedelta
import logging
from pathlib import Path
import stat
from typing import Any
from unittest.mock import patch

from custom_components.calendar_nevermiss import store as store_module
from custom_components.calendar_nevermiss.const import SAVE_DELAY_S, Outcome
from custom_components.calendar_nevermiss.models import (
    ErrorInfo,
    LedgerEntry,
    NotifierState,
    PendingItem,
    SuccessInfo,
)
from custom_components.calendar_nevermiss.store import NeverMissStore, async_remove_store, storage_key
from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant.common import async_fire_time_changed

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import storage
from homeassistant.helpers.storage import UnsupportedStorageVersionError

from .helpers import TZ, make_event

ENTRY_ID = "01ENTRYID"
KEY = f"calendar_nevermiss.{ENTRY_ID}"
NOW = datetime(2027, 3, 10, 12, 0, tzinfo=UTC)


def _state(*, scan: datetime | None = NOW, name: str = "Dentist") -> NotifierState:
    """Return a state holding one pending step, one ledger entry and the last results."""
    event = make_event(datetime(2027, 3, 10, 13, 0, tzinfo=TZ), summary=name)
    pending = PendingItem(
        event_key="k1",
        step_id="o0",
        recipient="alice",
        notify_at=NOW,
        expire_at=NOW + timedelta(minutes=30),
        event=event,
        created_at=NOW,
    )
    state = NotifierState.empty()
    state.pending[pending.key] = pending
    state.ledger[("k1", "o-15", "alice")] = LedgerEntry(
        "k1", "o-15", "alice", Outcome.SENT, NOW, NOW + timedelta(days=8)
    )
    state.last_scan_at = scan
    state.last_error = ErrorInfo(NOW, "alice", "o0", "k1", name, "boom")
    state.last_success = SuccessInfo(NOW, "bob", "o-15", "k1", name)
    return state


def _envelope(data: Any, *, version: int = 1, minor_version: int | None = 1) -> dict[str, Any]:
    """Return a Store envelope around ``data``."""
    envelope: dict[str, Any] = {"version": version, "key": KEY, "data": data}
    if minor_version is not None:
        envelope["minor_version"] = minor_version
    return envelope


def test_storage_key() -> None:
    """The key is the domain, a dot and the entry id."""
    assert storage_key(ENTRY_ID) == KEY


async def test_load_nothing_stored(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Without a file the state is empty and nothing is written."""
    state = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert state == NotifierState.empty()
    assert KEY not in hass_storage


async def test_save_writes_the_envelope(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """The file is under the entry key, at version 1.1, and holds ``to_dict``."""
    state = _state()

    await NeverMissStore(hass, ENTRY_ID).async_save(state)

    assert hass_storage[KEY]["version"] == 1
    assert hass_storage[KEY]["minor_version"] == 1
    assert hass_storage[KEY]["key"] == KEY
    assert hass_storage[KEY]["data"] == state.to_dict()


async def test_save_then_load_round_trip(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """What is saved is loaded back, by another store object as after a restart."""
    state = _state()
    await NeverMissStore(hass, ENTRY_ID).async_save(state)

    loaded = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert loaded == state


async def test_load_prefilled_storage(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """A file written by an earlier run is read through the Store."""
    hass_storage[KEY] = _envelope(_state().to_dict())

    loaded = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert loaded == _state()
    assert loaded.last_scan_at == NOW


@pytest.mark.parametrize("data", [["a", "list"], "text", 12, True])
async def test_load_non_mapping_data(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    data: Any,
) -> None:
    """Content that is not a mapping gives an empty state and a warning naming the key."""
    hass_storage[KEY] = _envelope(data)

    with caplog.at_level(logging.WARNING, logger=store_module.__name__):
        state = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert state == NotifierState.empty()
    assert KEY in caplog.text
    assert "not a mapping" in caplog.text


async def test_load_drops_a_bad_record_and_keeps_the_others(
    hass: HomeAssistant, hass_storage: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    """One unreadable record is dropped with a warning; the other records and the meta survive."""
    data = _state().to_dict()
    good = data["pending"][0]
    data["pending"] = [{**good, "event_key": "k0", "notify_at": "not a date"}, good, "junk"]
    hass_storage[KEY] = _envelope(data)

    with caplog.at_level(logging.WARNING):
        state = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert list(state.pending) == [("k1", "o0", "alice")]
    assert state.last_scan_at == NOW
    assert state.last_success is not None
    assert "Dropping an unreadable" in caplog.text


async def test_load_ignores_unknown_keys(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """A key added by a later version of the integration does not stop the load."""
    hass_storage[KEY] = _envelope({**_state().to_dict(), "future_section": [1, 2]})

    assert await NeverMissStore(hass, ENTRY_ID).async_load(TZ) == _state()


async def test_schedule_save_is_delayed_and_coalesced(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Several calls write once after the delay, with the state as it is then."""
    store = NeverMissStore(hass, ENTRY_ID)
    state = _state(scan=None)

    store.schedule_save(state)
    store.schedule_save(state)
    freezer.tick(timedelta(seconds=SAVE_DELAY_S - 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert KEY not in hass_storage

    state.last_scan_at = NOW
    store.schedule_save(state)
    freezer.tick(timedelta(seconds=SAVE_DELAY_S + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass_storage[KEY]["data"]["meta"]["last_scan_at"] == NOW.isoformat()
    assert await NeverMissStore(hass, ENTRY_ID).async_load(TZ) == state


async def test_schedule_save_serialises_at_write_time(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """A change made after ``schedule_save`` and before the write reaches the disk."""
    store = NeverMissStore(hass, ENTRY_ID)
    state = _state(name="Before")

    store.schedule_save(state)
    state.last_success = SuccessInfo(NOW, "bob", "o0", "k1", "After")
    freezer.tick(timedelta(seconds=SAVE_DELAY_S + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert hass_storage[KEY]["data"]["last_success"]["event_name"] == "After"


async def test_schedule_save_flushed_at_final_write(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """A pending write is flushed when Home Assistant stops, without waiting for the delay."""
    store = NeverMissStore(hass, ENTRY_ID)
    state = _state()

    store.schedule_save(state)
    assert KEY not in hass_storage
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()

    assert hass_storage[KEY]["data"] == state.to_dict()


async def test_async_remove_deletes_the_file(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """``async_remove`` deletes the key."""
    store = NeverMissStore(hass, ENTRY_ID)
    await store.async_save(_state())
    assert KEY in hass_storage

    await store.async_remove()

    assert KEY not in hass_storage


async def test_async_remove_cancels_a_pending_write(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """A write scheduled before the removal does not bring the file back."""
    store = NeverMissStore(hass, ENTRY_ID)
    await store.async_save(_state())
    store.schedule_save(_state())

    await store.async_remove()
    freezer.tick(timedelta(seconds=SAVE_DELAY_S + 1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()

    assert KEY not in hass_storage


async def test_async_remove_store_deletes_the_file_of_an_entry(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """The helper used when an entry is removed deletes its file and only its file."""
    other = "calendar_nevermiss.OTHER"
    hass_storage[KEY] = _envelope(_state().to_dict())
    hass_storage[other] = {**_envelope(_state().to_dict()), "key": other}

    await async_remove_store(hass, ENTRY_ID)

    assert KEY not in hass_storage
    assert other in hass_storage


async def test_async_remove_store_nothing_stored(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Removing an entry that never saved anything is harmless."""
    await async_remove_store(hass, ENTRY_ID)

    assert KEY not in hass_storage


@pytest.mark.parametrize("minor_version", [0, 2, 7, None])
async def test_minor_version_difference_keeps_the_data(
    hass: HomeAssistant, hass_storage: dict[str, Any], minor_version: int | None
) -> None:
    """Another minor version of the same major one is read as it is, and rewritten at the current version."""
    hass_storage[KEY] = _envelope(_state().to_dict(), minor_version=minor_version)

    loaded = await NeverMissStore(hass, ENTRY_ID).async_load(TZ)

    assert loaded == _state()
    if minor_version is not None:
        assert hass_storage[KEY]["minor_version"] == 1


async def test_newer_major_version_is_refused(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """A file written by a newer integration is not read."""
    hass_storage[KEY] = _envelope(_state().to_dict(), version=2)

    with pytest.raises(UnsupportedStorageVersionError):
        await NeverMissStore(hass, ENTRY_ID).async_load(TZ)


async def test_older_major_version_is_refused(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """No schema older than version 1 exists: a version 0 file cannot be migrated."""
    hass_storage[KEY] = _envelope(_state().to_dict(), version=0)

    with pytest.raises(NotImplementedError):
        await NeverMissStore(hass, ENTRY_ID).async_load(TZ)


async def test_store_file_is_private(hass: HomeAssistant, tmp_path: Path) -> None:
    """The file holds recipients and event titles: written through the real file writer, it is readable by its owner only."""
    # ``hass_storage`` replaces the file operations with a dictionary; the real ones are its base class.
    real_io = next(cls for cls in storage._FileStoreIO.__mro__ if cls.__name__ == "_FileStoreIO")
    hass.config.config_dir = str(tmp_path)

    with patch("homeassistant.helpers.storage._FileStoreIO", real_io):
        store = NeverMissStore(hass, ENTRY_ID)
        await store.async_save(_state())

    path = tmp_path / ".storage" / KEY
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
