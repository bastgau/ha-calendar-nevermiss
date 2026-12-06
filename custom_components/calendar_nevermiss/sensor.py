"""Sensors of the Calendar NeverMiss integration: the queue, the last error and the last success.

The sensors only read the snapshot of the coordinator; they never call the calendar or a notify service.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory
from homeassistant.core import callback

from .const import STATE_MAX_LEN
from .entity import NeverMissEntity

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from homeassistant.core import HomeAssistant
    from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

    from .coordinator import NeverMissConfigEntry, NeverMissCoordinator, NotifierSnapshot

# The coordinator never runs two passes at once and the entities only read its snapshot.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class NeverMissSensorDescription(SensorEntityDescription):
    """Describe a sensor of a notifier.

    Attributes:
        value_fn (Callable[[NotifierSnapshot], str | int | datetime | None]): The state, from the snapshot.
        attributes_fn (Callable[[NotifierSnapshot], dict[str, Any]]): The attributes, from the snapshot (English
        ``snake_case`` keys; values from the source keep the language of the source).

    """

    value_fn: Callable[[NotifierSnapshot], str | int | datetime | None]
    attributes_fn: Callable[[NotifierSnapshot], dict[str, Any]]


def _pending_attributes(snapshot: NotifierSnapshot) -> dict[str, Any]:
    """Return the attributes of the queue sensor.

    Args:
        snapshot (NotifierSnapshot): What the last pass left.

    Returns:
        dict[str, Any]: The number of queued "missed" notices and the first queued steps.

    """
    return {"missed_count": snapshot.missed_count, "items": list(snapshot.items)}


def _last_error_value(snapshot: NotifierSnapshot) -> str | None:
    """Return the state of the last-error sensor.

    Args:
        snapshot (NotifierSnapshot): What the last pass left.

    Returns:
        str | None: The message of the last failed send, cut to the length of a state; None when nothing failed.

    """
    if snapshot.last_error is None:
        return None
    return snapshot.last_error.message[:STATE_MAX_LEN]


def _last_error_attributes(snapshot: NotifierSnapshot) -> dict[str, Any]:
    """Return the attributes of the last-error sensor.

    Args:
        snapshot (NotifierSnapshot): What the last pass left.

    Returns:
        dict[str, Any]: What failed and when; empty when nothing failed.

    """
    error = snapshot.last_error
    if error is None:
        return {}
    return {
        "at": error.at.isoformat(),
        "recipient": error.recipient,
        "step_id": error.step_id,
        "event_key": error.event_key,
        "event_name": error.event_name,
    }


def _last_success_value(snapshot: NotifierSnapshot) -> datetime | None:
    """Return the state of the last-success sensor.

    Args:
        snapshot (NotifierSnapshot): What the last pass left.

    Returns:
        datetime | None: When the last step was delivered; None when none was.

    """
    return snapshot.last_success.at if snapshot.last_success is not None else None


def _last_success_attributes(snapshot: NotifierSnapshot) -> dict[str, Any]:
    """Return the attributes of the last-success sensor.

    Args:
        snapshot (NotifierSnapshot): What the last pass left.

    Returns:
        dict[str, Any]: What was delivered and to whom; empty when nothing was.

    """
    success = snapshot.last_success
    if success is None:
        return {}
    return {
        "recipient": success.recipient,
        "step_id": success.step_id,
        "event_key": success.event_key,
        "event_name": success.event_name,
    }


SENSORS: tuple[NeverMissSensorDescription, ...] = (
    NeverMissSensorDescription(
        key="pending",
        translation_key="pending",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda snapshot: snapshot.pending_count,
        attributes_fn=_pending_attributes,
    ),
    NeverMissSensorDescription(
        key="last_error",
        translation_key="last_error",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=_last_error_value,
        attributes_fn=_last_error_attributes,
    ),
    NeverMissSensorDescription(
        key="last_success",
        translation_key="last_success",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_last_success_value,
        attributes_fn=_last_success_attributes,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,  # noqa: ARG001  # pylint: disable=unused-argument
    entry: NeverMissConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors of a notifier.

    Args:
        hass (HomeAssistant): The Home Assistant instance.
        entry (NeverMissConfigEntry): The config entry of the notifier.
        async_add_entities (AddConfigEntryEntitiesCallback): Adds the entities to Home Assistant.

    """
    async_add_entities(NeverMissSensor(entry.runtime_data, entry, description) for description in SENSORS)


class NeverMissSensor(NeverMissEntity, SensorEntity):  # pyright: ignore[reportIncompatibleVariableOverride]
    """A sensor that reads one value of the snapshot of the coordinator.

    Attributes:
        entity_description (SensorEntityDescription): The description of the sensor.
        _description (NeverMissSensorDescription): What the sensor reads.
        _unrecorded_attributes (frozenset[str]): The list of queued steps changes every pass and is only useful now, so
        it is kept out of the history.

    """

    _unrecorded_attributes = frozenset({"items"})

    def __init__(
        self, coordinator: NeverMissCoordinator, entry: NeverMissConfigEntry, description: NeverMissSensorDescription
    ) -> None:
        """Initialise the sensor.

        Args:
            coordinator (NeverMissCoordinator): The coordinator of the notifier.
            entry (NeverMissConfigEntry): The config entry of the notifier.
            description (NeverMissSensorDescription): What the sensor reads.

        """
        super().__init__(coordinator, entry, description.key)
        self.entity_description = description
        self._description = description
        self._read_snapshot()

    def _read_snapshot(self) -> None:
        """Copy the state and the attributes from the snapshot of the coordinator."""
        snapshot = self.coordinator.data
        self._attr_native_value = self._description.value_fn(snapshot)
        self._attr_extra_state_attributes = self._description.attributes_fn(snapshot)

    @callback
    def _handle_coordinator_update(self) -> None:
        """Read the new snapshot, then write the state."""
        self._read_snapshot()
        super()._handle_coordinator_update()
