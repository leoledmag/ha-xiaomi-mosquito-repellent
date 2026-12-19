"""Power switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WX08ZMConfigEntry
from .entity import WX08ZMEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WX08ZMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch."""
    async_add_entities(
        WX08ZMPowerSwitch(coordinator, "power")
        for coordinator in entry.runtime_data.coordinators.values()
    )


class WX08ZMPowerSwitch(WX08ZMEntity, SwitchEntity):
    """Repellent on/off."""

    _attr_name = None  # main feature of the device

    @property
    def available(self) -> bool:
        """Controllable even before the first state was received."""
        return (
            super().available
            or self.coordinator.ble_power_configured
            or bool(self.coordinator.cloud and self.coordinator.did)
        )

    @property
    def is_on(self) -> bool | None:
        """Return the power state."""
        return self.coordinator.state.power

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Extra attributes."""
        state = self.coordinator.state
        return {
            "source": state.source,
            "last_bluetooth_update": state.last_ble,
            "last_cloud_update": state.last_cloud,
            "bluetooth_control_configured": self.coordinator.ble_power_configured,
            "last_error": state.last_error,
            "device_power_status": state.power_status,
            "minutes_to_next_change": state.schedule_delay,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self.coordinator.async_set_power(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self.coordinator.async_set_power(False)
