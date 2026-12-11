"""Xiaomi Mosquito Repellent (zimi.mosq.v1) integration."""

from __future__ import annotations

import json
import logging
from dataclasses import asdict, dataclass, field
from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .auth import XiaomiCredentials, mask
from .cloud import XiaomiCloud
from .const import (
    CONF_BEACONKEY,
    CONF_CLOUD_REGION,
    CONF_CREDENTIALS,
    CONF_DEVICES,
    CONF_DID,
    CONF_IGNORED,
    CONF_MAC,
    CONF_NAME,
    CONF_TOKEN,
    DOMAIN,
    OPT_AUTO_ADD,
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
from .devices import (
    account_unique_id,
    async_account_devices,
    async_complete_keys,
    configured_macs,
)
from .exceptions import XiaomiCloudAuthError, XiaomiCloudError
from .timers import BUTTON_SLOT, DAY_NAMES, Schedule

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.SENSOR,
    Platform.SWITCH,
]


@dataclass
class WX08ZMRuntime:
    """Objects of one config entry (a Xiaomi account or a manual device)."""

    cloud: XiaomiCloud | None
    coordinators: dict[str, WX08ZMCoordinator] = field(default_factory=dict)
    options_snapshot: dict[str, Any] = field(default_factory=dict)


type WX08ZMConfigEntry = ConfigEntry[WX08ZMRuntime]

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
        macs = {ident for domain, ident in device.identifiers if domain == DOMAIN}
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            for mac in macs:
                if coordinator := entry.runtime_data.coordinators.get(mac):
                    return coordinator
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


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Version 1 (one entry per repellent) -> 2 (one entry per Xiaomi account)."""
    if entry.version > 2:
        return False
    if entry.version == 1:
        data = dict(entry.data)
        mac = data.pop(CONF_MAC).upper()
        device = {CONF_NAME: entry.title}
        for key in (CONF_DID, CONF_TOKEN, CONF_BEACONKEY):
            if key in data:
                device[key] = data.pop(key)
        data[CONF_DEVICES] = {mac: device}
        unique_id = entry.unique_id
        if creds := data.get(CONF_CREDENTIALS):
            account_id = account_unique_id(str(creds["user_id"]), data.get(CONF_CLOUD_REGION))
            if not any(
                e.unique_id == account_id for e in hass.config_entries.async_entries(DOMAIN)
            ):
                unique_id = account_id
        hass.config_entries.async_update_entry(entry, data=data, unique_id=unique_id, version=2)
        _LOGGER.debug("Migrated %s to one entry per account", entry.title)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> bool:
    """Set up every repellent of a config entry."""
    cloud: XiaomiCloud | None = None
    if entry.data.get(CONF_CREDENTIALS):

        async def _save_credentials(creds: XiaomiCredentials) -> None:
            hass.config_entries.async_update_entry(
                entry, data={**entry.data, CONF_CREDENTIALS: creds.as_dict()}
            )
            _LOGGER.debug("Xiaomi session saved (userId=%s)", mask(creds.user_id))

        # Own session without cookie jar: login cookies are handled by hand.
        cloud = XiaomiCloud(
            async_create_clientsession(hass, cookie_jar=aiohttp.DummyCookieJar()),
            XiaomiCredentials.from_dict(entry.data[CONF_CREDENTIALS]),
            entry.data.get(CONF_CLOUD_REGION, "cn"),
            on_credentials_updated=_save_credentials,
        )
    runtime = WX08ZMRuntime(cloud=cloud, options_snapshot=dict(entry.options))
    for mac in entry.data.get(CONF_DEVICES, {}):
        coordinator = WX08ZMCoordinator(hass, entry, mac, cloud)
        runtime.coordinators[coordinator.mac] = coordinator
    entry.runtime_data = runtime

    for coordinator in runtime.coordinators.values():
        await coordinator.async_start()
        if cloud and coordinator.did:
            # first cloud read in the background; BLE advertisements usually win
            entry.async_create_background_task(
                hass, coordinator.async_refresh(), f"{DOMAIN}_first_refresh_{coordinator.mac}"
            )
    if cloud and entry.options.get(OPT_AUTO_ADD, True):
        entry.async_create_background_task(
            hass, _async_sync_devices(hass, entry), f"{DOMAIN}_sync_devices"
        )
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_sync_devices(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> None:
    """Add repellents bound to the account after setup, and refresh their keys."""
    cloud = entry.runtime_data.cloud
    if cloud is None:
        return
    try:
        account = await async_account_devices(cloud)
    except XiaomiCloudAuthError:
        entry.async_start_reauth(hass)
        return
    except XiaomiCloudError as err:
        _LOGGER.debug("Could not list the Xiaomi devices: %s", err)
        return
    devices = {mac: dict(dev) for mac, dev in entry.data.get(CONF_DEVICES, {}).items()}
    ignored = set(entry.data.get(CONF_IGNORED, []))
    elsewhere = configured_macs(hass, exclude_entry_id=entry.entry_id)
    changed = False
    for mac, dev in account.items():
        if mac in devices:
            # same device: keep the beacon key, update token/did if Xiaomi changed them
            current = devices[mac]
            for key in (CONF_DID, CONF_TOKEN):
                if dev[key] and current.get(key) != dev[key]:
                    current[key] = dev[key]
                    current.pop(CONF_BEACONKEY, None)  # re-bound: new beacon key
                    changed = True
        elif mac not in ignored and mac not in elsewhere:
            devices[mac] = dev
            changed = True
            _LOGGER.info("New repellent in the Xiaomi account: %s (%s)", dev[CONF_NAME], mac)
    if not changed:
        return
    try:
        await async_complete_keys(cloud, devices)
    except XiaomiCloudAuthError:
        entry.async_start_reauth(hass)
        return
    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_DEVICES: devices})
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_remove_config_entry_device(
    hass: HomeAssistant, entry: WX08ZMConfigEntry, device_entry: dr.DeviceEntry
) -> bool:
    """Let the user delete a repellent (it is not added again automatically)."""
    macs = {ident for domain, ident in device_entry.identifiers if domain == DOMAIN}
    devices = dict(entry.data.get(CONF_DEVICES, {}))
    if not macs & set(devices):
        return True
    for mac in macs:
        devices.pop(mac, None)
    ignored = sorted(set(entry.data.get(CONF_IGNORED, [])) | macs)
    hass.config_entries.async_update_entry(
        entry, data={**entry.data, CONF_DEVICES: devices, CONF_IGNORED: ignored}
    )
    hass.config_entries.async_schedule_reload(entry.entry_id)
    return True


async def _async_update_listener(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> None:
    """Reload when options change (not when the cached cloud session is saved)."""
    if dict(entry.options) != entry.runtime_data.options_snapshot:
        await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: WX08ZMConfigEntry) -> bool:
    """Unload a config entry."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        for coordinator in entry.runtime_data.coordinators.values():
            coordinator.async_stop()
    return unloaded
