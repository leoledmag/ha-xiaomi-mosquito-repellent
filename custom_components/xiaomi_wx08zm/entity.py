"""Base entity."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MANUFACTURER, MODEL, MODEL_NAME
from .coordinator import WX08ZMCoordinator


class WX08ZMEntity(CoordinatorEntity[WX08ZMCoordinator]):
    """Common entity for the WX08ZM."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: WX08ZMCoordinator, key: str) -> None:
        """Initialize."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.mac}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.mac)},
            connections={(CONNECTION_BLUETOOTH, coordinator.mac)},
            manufacturer=MANUFACTURER,
            model=MODEL_NAME,
            model_id=MODEL,
            name=coordinator.config_entry.title,
            sw_version=coordinator.state.firmware,
        )

    @property
    def available(self) -> bool:
        """Entity availability."""
        return self.coordinator.available
