"""The Calendar NeverMiss integration.

A notifier is one config entry: one calendar, its recipients and its reminder rules. Setting it up loads the default
texts of the language of Home Assistant, the stored queue and the configuration, then starts the one-minute loop of the
coordinator once Home Assistant is running.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from homeassistant.const import Platform
from homeassistant.exceptions import (
    ConfigEntryError,
    ConfigEntryNotReady,
    HomeAssistantError,
    UnsupportedStorageVersionError,
)
from homeassistant.helpers import config_validation as cv, issue_registry as ir
from homeassistant.util import dt as dt_util

from .catchup import apply_config
from .const import DOMAIN, ISSUE_DATA_ENTRY_ID, ISSUE_UNSUPPORTED_STORAGE, PLATFORMS, unsupported_storage_issue_id
from .coordinator import NeverMissConfigEntry, NeverMissCoordinator
from .i18n import async_load_default_texts
from .models import NotifierConfig
from .services import async_register_services
from .store import NeverMissStore, async_remove_store, storage_key

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.typing import ConfigType

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)  # type: ignore[no-untyped-call]  # pylint: disable=invalid-name

_PLATFORMS: list[Platform] = [Platform(name) for name in PLATFORMS]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:  # noqa: ARG001
    """Set up the integration (nothing is configured in YAML).

    The four actions are registered here, once, whether or not an entry exists.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        config (ConfigType): The YAML configuration, unused.

    Returns:
        bool: Always True.

    """
    async_register_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool:
    """Set up a notifier from a config entry.

    Nothing here depends on the calendar or on the notify services: a calendar that is missing is a read failure that
    the loop handles, so the queue keeps retrying. The one case of ``ConfigEntryNotReady`` is a stored file that cannot
    be read now (an I/O error): Home Assistant retries the setup.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry.

    Returns:
        bool: True when the notifier is set up.

    Raises:
        ConfigEntryError: The stored state was written by a newer version of the integration.
        ConfigEntryNotReady: The stored state could not be read (I/O error); Home Assistant retries.

    """
    defaults = await async_load_default_texts(hass)
    config = NotifierConfig.from_entry(entry.data, entry.options, defaults)

    store = NeverMissStore(hass, entry.entry_id)
    try:
        state = await store.async_load(dt_util.get_default_time_zone())
    except UnsupportedStorageVersionError as err:
        # Starting from an empty queue would overwrite a file a newer version can still read. An entry in error has no
        # entities, so the way out is a Repairs issue, created before the raise: nothing runs after it.
        ir.async_create_issue(
            hass,
            DOMAIN,
            unsupported_storage_issue_id(entry.entry_id),
            config_entry_id=entry.entry_id,
            data={ISSUE_DATA_ENTRY_ID: entry.entry_id},
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=ISSUE_UNSUPPORTED_STORAGE,
            translation_placeholders={"title": entry.title, "storage_key": storage_key(entry.entry_id)},
        )
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="unsupported_storage_version",
            translation_placeholders={"storage_key": storage_key(entry.entry_id)},
        ) from err
    except (HomeAssistantError, OSError) as err:
        # Not an empty queue: starting from nothing would re-send what the unreadable file records as sent.
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="storage_unreadable",
            translation_placeholders={"storage_key": storage_key(entry.entry_id)},
        ) from err
    ir.async_delete_issue(hass, DOMAIN, unsupported_storage_issue_id(entry.entry_id))

    queued = len(state.pending) + len(state.missed)
    apply_config(state, config)
    if dropped := queued - len(state.pending) - len(state.missed):
        _LOGGER.info("Dropped %d queued item(s) that the configuration no longer allows", dropped)

    coordinator = NeverMissCoordinator(hass, entry, config, defaults, store, state)
    # The entities have data before the first pass.
    coordinator.async_set_updated_data(coordinator.snapshot())
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, _PLATFORMS)
    coordinator.async_start()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> bool:
    """Unload a notifier, keeping its queue for the next setup.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry.

    Returns:
        bool: True when the notifier was unloaded.

    """
    unloaded = await hass.config_entries.async_unload_platforms(entry, _PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown_save()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: NeverMissConfigEntry) -> None:
    """Delete the stored state of a notifier that is being removed.

    Normally the entry was unloaded first, which saved the state and cancelled any delayed write. If it is still loaded
    (a failed unload), the state is saved first for the same reason: a delayed write left pending would recreate the
    file after its removal.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry.

    """
    coordinator: NeverMissCoordinator | None = getattr(entry, "runtime_data", None)
    if coordinator is not None:
        await coordinator.async_shutdown_save()
    await async_remove_store(hass, entry.entry_id)
    # Home Assistant also clears the issues linked to the entry; deleting it here keeps the rule explicit.
    ir.async_delete_issue(hass, DOMAIN, unsupported_storage_issue_id(entry.entry_id))
