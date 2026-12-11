"""Binary sensors."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WX08ZMConfigEntry
from .const import DEFAULT_TABLET_LOW, OPT_TABLET_LOW
from .entity import WX08ZMEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WX08ZMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors."""
    async_add_entities(
        entity
        for coordinator in entry.runtime_data.coordinators.values()
        for entity in (
            WX08ZMTabletLow(coordinator, "tablet_low"),
            WX08ZMBleReachable(coordinator, "bluetooth"),
        )
    )


class WX08ZMTabletLow(WX08ZMEntity, BinarySensorEntity):
    """Tablet must be replaced."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def is_on(self) -> bool | None:
        """Return True when the tablet is (almost) used up."""
        tablet = self.coordinator.state.tablet
        if tablet is None:
            return None
        return tablet <= self.coordinator.options.get(OPT_TABLET_LOW, DEFAULT_TABLET_LOW)


class WX08ZMBleReachable(WX08ZMEntity, BinarySensorEntity):
    """Advertisements received recently."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True when the device is heard over Bluetooth."""
        return self.coordinator.ble_fresh
