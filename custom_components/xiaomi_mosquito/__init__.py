"""Xiaomi Mosquito Repellent (zimi.mosq.v1) integration."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr

from .const import (
    DOMAIN,
    SERVICE_BLE_DISCOVER,
    SERVICE_BLE_READ,
    SERVICE_BLE_WRITE,
    SERVICE_CLOUD_REFRESH,
    SERVICE_DELETE_SCHEDULE,
    SERVICE_FETCH_PLUGIN,
    SERVICE_GET_SCHEDULES,
    SERVICE_SET_SCHEDULE,
)
from .coordinator import WX08ZMCoordinator
from .timers import BUTTON_SLOT, DAY_NAMES, Schedule

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
]

type WX08ZMConfigEntry = ConfigEntry[WX08ZMCoordinator]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

ATTR_DEVICE_ID = "device_id"
SCHEMA_DEVICE = vol.Schema({vol.Required(ATTR_DEVICE_ID): cv.string})
SCHEMA_WRITE = SCHEMA_DEVICE.extend(
    {
        vol.Required("characteristic"): cv.string,
        vol.Required("payload"): cv.string,
        vol.Optional("encrypt", default=False): cv.boolean,
        vol.Optional("login", default=True): cv.boolean,
        vol.Optional("service"): cv.string,
    }
)

SCHEMA_SET_SCHEDULE = SCHEMA_DEVICE.extend(
    {
        vol.Optional("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=BUTTON_SLOT)),
        vol.Optional("enabled", default=True): cv.boolean,
        vol.Required("start"): cv.time,
        vol.Required("end"): cv.time,
        vol.Optional("days", default=list): vol.All(cv.ensure_list, [vol.In(DAY_NAMES)]),
    }
)
SCHEMA_DELETE_SCHEDULE = SCHEMA_DEVICE.extend(
    {vol.Required("slot"): vol.All(vol.Coerce(int), vol.Range(min=0, max=BUTTON_SLOT))}
)


def _coordinator_from_call(hass: HomeAssistant, call: ServiceCall) -> WX08ZMCoordinator:
    device = dr.async_get(hass).async_get(call.data[ATTR_DEVICE_ID])
    if device:
        entry_ids = getattr(device, "config_entry_id", None)
        entry_ids = [entry_ids] if entry_ids else device.config_entries
        for entry_id in entry_ids:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry and entry.domain == DOMAIN and hasattr(entry, "runtime_data"):
                return entry.runtime_data
    raise ServiceValidationError("Device is not a WX08ZM of this integration")


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Register services."""

    async def ble_discover(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        gatt = await coordinator.async_ble_discover()
        _LOGGER.info("WX08ZM %s GATT table: %s", coordinator.mac, json.dumps(gatt))
        return {"services": gatt}

    async def ble_write(call: ServiceCall) -> None:
        coordinator = _coordinator_from_call(hass, call)
        try:
            payload = bytes.fromhex(call.data["payload"].replace(" ", ""))
        except ValueError as err:
            raise ServiceValidationError("payload must be hexadecimal") from err
        await coordinator.async_ble_write(
            call.data["characteristic"],
            payload,
            call.data["encrypt"],
            call.data["login"],
            call.data.get("service"),
        )

    async def get_schedules(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        return {"schedules": await coordinator.async_read_schedules()}

    async def set_schedule(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        slot = call.data.get("slot")
        if slot is None:
            slot = await coordinator.async_free_slot()
        schedule = Schedule(
            slot=slot,
            enabled=call.data["enabled"],
            start=call.data["start"],
            end=call.data["end"],
            days=list(dict.fromkeys(call.data["days"])),
        )
        return {"schedules": await coordinator.async_set_schedule(schedule)}

    async def delete_schedule(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        return {"schedules": await coordinator.async_delete_schedule(call.data["slot"])}

    async def ble_read(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        status = await coordinator.async_ble_read()
        return asdict(status)

    async def fetch_plugin(call: ServiceCall) -> ServiceResponse:
        coordinator = _coordinator_from_call(hass, call)
        path = await coordinator.async_fetch_plugin()
        return {"path": path}

    async def cloud_refresh(call: ServiceCall) -> None:
        coordinator = _coordinator_from_call(hass, call)
        await coordinator.async_cloud_refresh()

    hass.services.async_register(
        DOMAIN,
        SERVICE_BLE_DISCOVER,
        ble_discover,
        SCHEMA_DEVICE,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, SERVICE_BLE_WRITE, ble_write, SCHEMA_WRITE)
    hass.services.async_register(
        DOMAIN,
        SERVICE_BLE_READ,
        ble_read,
        SCHEMA_DEVICE,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_FETCH_PLUGIN,
        fetch_plugin,
        SCHEMA_DEVICE,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, SERVICE_CLOUD_REFRESH, cloud_refresh, SCHEMA_DEVICE)
    for name, handler, schema in (
        (SERVICE_GET_SCHEDULES, get_schedules, SCHEMA_DEVICE),
        (SERVICE_SET_SCHEDULE, set_schedule, SCHEMA_SET_SCHEDULE),
        (SERVICE_DELETE_SCHEDULE, delete_schedule, SCHEMA_DELETE_SCHEDULE),
    ):
        hass.services.async_register(
            DOMAIN, name, handler, schema, supports_response=SupportsResponse.OPTIONAL
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> bool:
    """Set up a WX08ZM from a config entry."""
    coordinator = WX08ZMCoordinator(hass, entry)
    entry.runtime_data = coordinator
    await coordinator.async_start()
    if coordinator.cloud and coordinator.did:
        # first cloud read in the background; BLE advertisements usually win
        entry.async_create_background_task(
            hass, coordinator.async_refresh(), f"{DOMAIN}_first_refresh"
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> None:
    """Reload when options change (not when the cached cloud session is saved)."""
    if dict(entry.options) != entry.runtime_data.options_snapshot:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        entry.runtime_data.async_stop()
    return unloaded
