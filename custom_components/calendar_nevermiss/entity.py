"""Base class of the entities of the Calendar NeverMiss integration.

Every entity of a notifier belongs to one device (the notifier) and reads the snapshot that the coordinator builds after
each pass. The entity names come from the translation keys, never from hard-coded strings.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NeverMissCoordinator

if TYPE_CHECKING:
    from .coordinator import NeverMissConfigEntry


class NeverMissEntity(CoordinatorEntity[NeverMissCoordinator]):
    """An entity of a notifier: named from its translation key, attached to the notifier's device.

    Attributes:
        _attr_has_entity_name (bool): True: the name of the entity is the name of its translation key, under the device.
        _attr_translation_key (str): The key of the entity, which names it.
        _attr_unique_id (str): ``<entry_id>_<key>``.
        _attr_device_info (DeviceInfo): The notifier, as a service device.

    """

    _attr_has_entity_name = True

    def __init__(self, coordinator: NeverMissCoordinator, entry: NeverMissConfigEntry, key: str) -> None:
        """Initialise the entity.

        Args:
            coordinator (NeverMissCoordinator): The coordinator of the notifier.
            entry (NeverMissConfigEntry): The config entry of the notifier.
            key (str): The key of the entity, also its translation key; the unique id is ``<entry_id>_<key>``.

        """
        super().__init__(coordinator)
        self._attr_translation_key = key
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            entry_type=DeviceEntryType.SERVICE,
        )
