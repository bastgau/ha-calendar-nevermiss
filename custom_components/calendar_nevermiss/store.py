"""Persistence of the notifier state (Store, schema v1).

One file per config entry, ``.storage/calendar_nevermiss.<entry_id>``. The content is the ``NotifierState.to_dict`` form;
the schema version lives in the Store envelope.
"""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import TYPE_CHECKING, Any, cast

from homeassistant.helpers.storage import Store

from .const import DOMAIN, SAVE_DELAY_S
from .models import NotifierState

if TYPE_CHECKING:
    from datetime import tzinfo

    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
STORAGE_MINOR_VERSION = 1


def storage_key(entry_id: str) -> str:
    """Return the Store key of a config entry.

    Args:
        entry_id (str): The id of the config entry.

    Returns:
        str: The key, ``calendar_nevermiss.<entry_id>``.

    """
    return f"{DOMAIN}.{entry_id}"


class _VersionedStore(Store[dict[str, Any]]):
    """A Store that knows no older schema: version 1 is the first one."""

    async def _async_migrate_func(
        self,
        old_major_version: int,
        old_minor_version: int,
        old_data: dict[str, Any],
    ) -> dict[str, Any]:
        """Refuse to migrate: no other schema version exists yet.

        Home Assistant catches the error when only the minor version differs and keeps the data as it is.

        Args:
            old_major_version (int): The major version found on disk.
            old_minor_version (int): The minor version found on disk.
            old_data (dict[str, Any]): The data found on disk.

        Returns:
            dict[str, Any]: Never returned.

        Raises:
            NotImplementedError: Always.

        """
        msg = f"No migration from storage version {old_major_version}.{old_minor_version}"
        raise NotImplementedError(msg)


def _new_store(hass: HomeAssistant, entry_id: str) -> _VersionedStore:
    """Build the Store of a config entry.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry_id (str): The id of the config entry.

    Returns:
        _VersionedStore: The store, private because recipients and event titles are personal data.

    """
    return _VersionedStore(
        hass,
        STORAGE_VERSION,
        storage_key(entry_id),
        private=True,
        minor_version=STORAGE_MINOR_VERSION,
    )


class NeverMissStore:
    """Read and write the state of one notifier.

    Attributes:
        _store (_VersionedStore): The Home Assistant Store holding the file.

    """

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialise the store.

        Args:
            hass (HomeAssistant): The Home Assistant instance.
            entry_id (str): The id of the config entry.

        """
        self._store = _new_store(hass, entry_id)

    async def async_load(self, tz: tzinfo) -> NotifierState:
        """Load the state.

        A missing file, or content that is not a mapping, gives an empty state; a corrupt file is renamed by the Store,
        which also raises a repair issue. Records that cannot be parsed are dropped by ``NotifierState.from_dict``.

        Args:
            tz (tzinfo): The time zone of Home Assistant, used to rebuild all-day events.

        Returns:
            NotifierState: The stored state, or an empty one.

        """
        data = await self._store.async_load()
        if data is None:
            return NotifierState.empty()
        if not isinstance(cast("Any", data), Mapping):
            _LOGGER.warning("Ignoring the stored state of %s: it is not a mapping", self._store.key)
            return NotifierState.empty()
        return NotifierState.from_dict(data, tz)

    async def async_save(self, state: NotifierState) -> None:
        """Write the state now.

        Args:
            state (NotifierState): The state to store.

        """
        await self._store.async_save(state.to_dict())

    def schedule_save(self, state: NotifierState) -> None:
        """Write the state after a short delay, coalescing the calls.

        The state is serialised when the write happens, so it is the latest one that reaches the disk. A pending write
        is flushed when Home Assistant stops.

        Args:
            state (NotifierState): The state to store.

        """
        self._store.async_delay_save(state.to_dict, SAVE_DELAY_S)

    async def async_remove(self) -> None:
        """Delete the file and cancel any pending write."""
        await self._store.async_remove()


async def async_remove_store(hass: HomeAssistant, entry_id: str) -> None:
    """Delete the stored state of a config entry that is being removed.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry_id (str): The id of the config entry.

    """
    await _new_store(hass, entry_id).async_remove()
