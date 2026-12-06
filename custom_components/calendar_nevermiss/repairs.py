"""Repairs: the fix flow of the "stored data from a newer version" issue.

When the stored data of a notifier was written by a newer version, the entry refuses to start and has no entities, so
the only way to offer an action is a fixable Repairs issue (created by ``__init__.py``). Its fix flow asks for a
confirmation, deletes the stored file and reloads the entry. This module imports ``const`` and ``store`` only, never
the coordinator: an entry in error has none.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.components.repairs import ConfirmRepairFlow, RepairsFlow, RepairsFlowResult
from homeassistant.config_entries import ConfigEntryState

from .const import DOMAIN, ISSUE_DATA_ENTRY_ID, ISSUE_UNSUPPORTED_STORAGE
from .store import async_remove_store

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)


class PurgeStorageRepairFlow(ConfirmRepairFlow):
    """Confirm, then delete the stored data of one notifier and reload it.

    Attributes:
        _entry_id (str | None): The id of the config entry concerned, from the data of the issue.

    """

    def __init__(self, entry_id: str | None) -> None:
        """Initialise the flow.

        Args:
            entry_id (str | None): The id of the config entry concerned, or None when the issue holds none.

        """
        super().__init__()
        self._entry_id = entry_id

    async def async_step_confirm(self, user_input: dict[str, str] | None = None) -> RepairsFlowResult:
        """Show the confirmation, then purge the stored data.

        The purge happens only for an entry that exists and is still in error: a form opened earlier may be confirmed
        after the entry started again, and then the file holds live data that must not be deleted.

        Args:
            user_input (dict[str, str] | None): None to show the form, an empty dictionary once confirmed.

        Returns:
            RepairsFlowResult: The form, an abort (``entry_not_found``, ``not_in_error``), or the end of the flow.

        """
        if user_input is None:
            return await super().async_step_confirm(None)

        entry = self.hass.config_entries.async_get_entry(self._entry_id) if self._entry_id is not None else None
        if entry is None or entry.domain != DOMAIN:
            return self.async_abort(reason="entry_not_found")
        if entry.state is not ConfigEntryState.SETUP_ERROR:
            return self.async_abort(reason="not_in_error")

        # The entry in error owns no store with a pending write: setup raised before the coordinator was built.
        await async_remove_store(self.hass, entry.entry_id)
        _LOGGER.warning("Purged the stored data of %s (written by a newer version)", entry.title)
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_create_entry(data={})


async def async_create_fix_flow(
    hass: HomeAssistant,  # noqa: ARG001  # pylint: disable=unused-argument
    issue_id: str,
    data: dict[str, str | int | float | None] | None,
) -> RepairsFlow:
    """Create the fix flow of a fixable issue of this integration.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        issue_id (str): The id of the issue.
        data (dict[str, str | int | float | None] | None): The data of the issue.

    Returns:
        RepairsFlow: The purge flow for the "stored data from a newer version" issue. Any other id cannot happen (it is
        the only fixable issue created here); it gets a plain confirmation that closes the issue.

    """
    if issue_id.startswith(ISSUE_UNSUPPORTED_STORAGE):
        entry_id = data.get(ISSUE_DATA_ENTRY_ID) if data is not None else None
        return PurgeStorageRepairFlow(entry_id if isinstance(entry_id, str) else None)
    return ConfirmRepairFlow()
