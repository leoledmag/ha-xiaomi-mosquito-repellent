"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WX08ZMConfigEntry
from .coordinator import WX08ZMState
from .entity import WX08ZMEntity


@dataclass(frozen=True, kw_only=True)
class WX08ZMSensorDescription(SensorEntityDescription):
    """Sensor description."""

    value_fn: Callable[[WX08ZMState], Any]
    attrs_fn: Callable[[WX08ZMState], dict[str, Any]] | None = None


SENSORS: tuple[WX08ZMSensorDescription, ...] = (
    WX08ZMSensorDescription(
        key="tablet",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda s: s.tablet,
    ),
    WX08ZMSensorDescription(
        key="battery",
        device_class=SensorDeviceClass.BATTERY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.battery,
    ),
    WX08ZMSensorDescription(
        key="rssi",
        device_class=SensorDeviceClass.SIGNAL_STRENGTH,
        native_unit_of_measurement=SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda s: s.rssi,
    ),
    WX08ZMSensorDescription(
        key="source",
        device_class=SensorDeviceClass.ENUM,
        options=["bluetooth", "cloud", "command"],
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: s.source,
    ),
    WX08ZMSensorDescription(
        key="schedules",
        value_fn=lambda s: (
            None
            if s.schedules is None
            else sum(1 for x in s.schedules if x["enabled"] and not x["button_schedule"])
        ),
        attrs_fn=lambda s: {
            "schedules": s.schedules or [],
            "minutes_to_next_change": s.schedule_delay,
            "read_at": s.schedules_read,
        },
    ),
    WX08ZMSensorDescription(
        key="last_seen",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: max((d for d in (s.last_ble, s.last_cloud) if d), default=None),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WX08ZMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors."""
    async_add_entities(
        WX08ZMSensor(coordinator, description)
        for coordinator in entry.runtime_data.coordinators.values()
        for description in SENSORS
    )


class WX08ZMSensor(WX08ZMEntity, SensorEntity):
    """WX08ZM sensor."""

    entity_description: WX08ZMSensorDescription

    def __init__(self, coordinator, description: WX08ZMSensorDescription) -> None:
        """Initialize."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Diagnostics stay available."""
        if self.entity_description.key in ("source", "last_seen", "rssi", "schedules"):
            return True
        return super().available

    @property
    def native_value(self) -> Any:
        """Return the value."""
        return self.entity_description.value_fn(self.coordinator.state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes."""
        if self.entity_description.attrs_fn is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.state)
