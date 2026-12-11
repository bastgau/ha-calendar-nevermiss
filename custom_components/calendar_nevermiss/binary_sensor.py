"""Binary sensor of the Calendar NeverMiss integration: a send problem.

It is on while at least one queued step or notice has failed to be sent and is still being retried.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import callback

from .entity import NeverMissEntity

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import NeverMissConfigEntry, NeverMissCoordinator

# The coordinator never runs two passes at once and the entities only read its snapshot.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001  # pylint: disable=unused-argument
    entry: NeverMissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensor of a notifier.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry of the notifier.
        async_add_entities (AddConfigEntryEntitiesCallback): Adds the entities to Home Assistant.

    """
    async_add_entities([NeverMissSendProblem(entry.runtime_data, entry)])


class NeverMissSendProblem(NeverMissEntity, BinarySensorEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """On while a queued step or notice has failed at least once and carries an error.

    Attributes:
        _attr_device_class (BinarySensorDeviceClass): Problem.

    """

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, coordinator: NeverMissCoordinator, entry: NeverMissConfigEntry) -> None:
        """Initialise the binary sensor.

        Args:
            coordinator (NeverMissCoordinator): The coordinator of the notifier.
            entry (NeverMissConfigEntry): The config entry of the notifier.

        """
        super().__init__(coordinator, entry, "send_problem")
        self._read_snapshot()

    def _read_snapshot(self) -> None:
        """Copy the state and the attribute from the snapshot of the coordinator."""
        failing = self.coordinator.data.failing_count
        self._attr_is_on = failing > 0
        self._attr_extra_state_attributes = {"failing_count": failing}

    @callback
    def _handle_coordinator_update(self) -> None:
        """Read the new snapshot, then write the state."""
        self._read_snapshot()
        super()._handle_coordinator_update()
