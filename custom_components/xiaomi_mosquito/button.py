"""Buttons."""

from __future__ import annotations

from homeassistant.components import persistent_notification
from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import WX08ZMConfigEntry
from .entity import WX08ZMEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WX08ZMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up buttons."""
    entities: list[ButtonEntity] = []
    for coordinator in entry.runtime_data.coordinators.values():
        entities.append(WX08ZMDiscoverButton(coordinator, "ble_discover"))
        if coordinator.token:
            entities.append(WX08ZMBleReadButton(coordinator, "ble_read"))
            entities.append(WX08ZMReadSchedulesButton(coordinator, "read_schedules"))
        if coordinator.cloud:
            entities.append(WX08ZMCloudRefreshButton(coordinator, "cloud_refresh"))
    async_add_entities(entities)


class WX08ZMCloudRefreshButton(WX08ZMEntity, ButtonEntity):
    """Refresh from Xiaomi cloud."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    async def async_press(self) -> None:
        """Refresh."""
        await self.coordinator.async_cloud_refresh()


class WX08ZMBleReadButton(WX08ZMEntity, ButtonEntity):
    """Connect by Bluetooth and read power, tablet and battery."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    async def async_press(self) -> None:
        """Read."""
        await self.coordinator.async_ble_read()


class WX08ZMReadSchedulesButton(WX08ZMEntity, ButtonEntity):
    """Read the schedules stored in the repellent."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    async def async_press(self) -> None:
        """Read."""
        await self.coordinator.async_read_schedules()


class WX08ZMDiscoverButton(WX08ZMEntity, ButtonEntity):
    """Connect, log in and dump the GATT table."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_entity_registry_enabled_default = False

    @property
    def available(self) -> bool:
        """Always available."""
        return True

    async def async_press(self) -> None:
        """Run discovery and show the result."""
        gatt = await self.coordinator.async_ble_discover()
        lines = []
        for service in gatt:
            lines.append(f"**{service['uuid']}**")
            for char in service["characteristics"]:
                value = char.get("value") or ""
                lines.append(
                    f"- `{char['uuid']}` h={char['handle']} {','.join(char['properties'])} {value}"
                )
        persistent_notification.async_create(
            self.hass,
            "\n".join(lines) or "No services found",
            title=f"WX08ZM {self.coordinator.mac} GATT",
            notification_id=f"wx08zm_gatt_{self.coordinator.mac}",
        )
