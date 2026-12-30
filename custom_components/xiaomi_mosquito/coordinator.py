"""Coordinator: merges passive BLE, active BLE and Xiaomi cloud."""

from __future__ import annotations

import asyncio
import json
import logging
import zipfile
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from bleak_retry_connector import BleakClientWithServiceCache, establish_connection
from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import (
    async_get_clientsession,
)
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .ble import (
    BleError,
    LegacySession,
    ZimiStatus,
    dump_gatt,
    legacy_login,
    read_status,
    read_timers,
    set_power,
    sync_clock,
    write_payload,
    write_timer,
)
from .cloud import XiaomiCloud
from .const import (
    CONF_BEACONKEY,
    CONF_DEVICES,
    CONF_DID,
    CONF_NAME,
    CONF_SCHEDULE_OFFSET,
    CONF_TOKEN,
    CONTROL_AUTO,
    CONTROL_BLE,
    CONTROL_CLOUD,
    DEFAULT_BLE_STALE,
    DEFAULT_CLOUD_POLL,
    DOMAIN,
    MODEL,
    OPT_BLE_ENCRYPT,
    OPT_BLE_POWER_CHAR,
    OPT_BLE_POWER_OFF,
    OPT_BLE_POWER_ON,
    OPT_BLE_STALE,
    OPT_CLOUD_POLL,
    OPT_CONTROL_MODE,
    OPT_DST_ADJUST,
    SERVICE_FE95,
    SOURCE_BLE,
    SOURCE_CLOUD,
    SOURCE_COMMAND,
    SPEC_BATTERY,
    SPEC_POWER,
    SPEC_TABLET,
)
from .exceptions import XiaomiCloudAuthError, XiaomiCloudError
from .mibeacon import MiBeaconError, MiBeaconKeyError, parse_mibeacon
from .timers import (
    APP_SLOTS,
    BUTTON_SLOT,
    DeviceTimer,
    Schedule,
    from_device,
    reoffset,
    to_device,
)

_LOGGER = logging.getLogger(__name__)


@dataclass
class WX08ZMState:
    """Current known state of the device."""

    power: bool | None = None
    tablet: int | None = None
    battery: int | None = None
    rssi: int | None = None
    source: str | None = None
    last_ble: datetime | None = None
    last_cloud: datetime | None = None
    cloud_online: bool | None = None
    firmware: str | None = None
    beacon_key_ok: bool | None = None
    last_error: str | None = None
    gatt: list[dict[str, Any]] = field(default_factory=list)
    power_status: int | None = None  # raw byte of FE01/0001
    schedule_delay: int | None = None  # minutes to the next scheduled change
    schedules: list[dict[str, Any]] | None = None  # None until read
    schedules_read: datetime | None = None


def _hex(value: str | None) -> bytes | None:
    if not value:
        return None
    value = value.replace(" ", "").replace(":", "")
    return bytes.fromhex(value)


class WX08ZMCoordinator(DataUpdateCoordinator[WX08ZMState]):
    """Keeps the state of one WX08ZM."""

    config_entry: ConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        mac: str,
        cloud: XiaomiCloud | None,
    ) -> None:
        """Initialize one repellent of the entry."""
        self.mac: str = mac.upper()
        self.cloud = cloud
        poll = entry.options.get(OPT_CLOUD_POLL, DEFAULT_CLOUD_POLL)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {self.mac}",
            update_interval=timedelta(minutes=poll) if cloud and poll else None,
            always_update=True,
        )
        self.state = WX08ZMState()
        self.data = self.state
        self._ble_lock = asyncio.Lock()
        self._unsub_ble: Any = None
        self._unsub_dst: Any = None
        self._logged_bad_key = False

    # ----------------------------------------------------------- properties
    @property
    def device(self) -> dict[str, Any]:
        """This repellent's stored data (did, token, beacon key, name)."""
        return self.config_entry.data.get(CONF_DEVICES, {}).get(self.mac, {})

    @property
    def device_name(self) -> str:
        """Name shown in Home Assistant."""
        return self.device.get(CONF_NAME) or f"WX08ZM {self.mac[-5:]}"

    @property
    def did(self) -> str | None:
        """Xiaomi device id."""
        return self.device.get(CONF_DID)

    @property
    def token(self) -> bytes | None:
        """12 byte BLE token."""
        return _hex(self.device.get(CONF_TOKEN))

    @property
    def beaconkey(self) -> bytes | None:
        """Beacon key."""
        return _hex(self.device.get(CONF_BEACONKEY))

    @property
    def options(self) -> dict[str, Any]:
        """Entry options."""
        return dict(self.config_entry.options)

    @property
    def ble_fresh(self) -> bool:
        """Return True when a BLE advertisement was received recently."""
        if not self.state.last_ble:
            return False
        stale = self.options.get(OPT_BLE_STALE, DEFAULT_BLE_STALE)
        return dt_util.utcnow() - self.state.last_ble < timedelta(minutes=stale)

    @property
    def available(self) -> bool:
        """Device availability."""
        if self.ble_fresh:
            return True
        if self.state.last_cloud and self.state.cloud_online:
            return True
        return bool(
            self.state.last_cloud
            and dt_util.utcnow() - self.state.last_cloud < timedelta(minutes=30)
            and self.state.power is not None
        )

    @property
    def ble_custom_command(self) -> bool:
        """True when the user configured a custom BLE power command in the options."""
        opts = self.options
        return bool(
            opts.get(OPT_BLE_POWER_CHAR)
            and opts.get(OPT_BLE_POWER_ON)
            and opts.get(OPT_BLE_POWER_OFF)
        )

    @property
    def ble_power_configured(self) -> bool:
        """True when the repellent can be switched by Bluetooth (needs the BLE token)."""
        return bool(self.token) or self.ble_custom_command

    # ---------------------------------------------------------------- setup
    async def async_start(self) -> None:
        """Start listening to advertisements."""
        self._unsub_ble = bluetooth.async_register_callback(
            self.hass,
            self._async_handle_bluetooth,
            bluetooth.BluetoothCallbackMatcher(address=self.mac, connectable=False),
            bluetooth.BluetoothScanningMode.PASSIVE,
        )
        if last := bluetooth.async_last_service_info(self.hass, self.mac, connectable=False):
            self._async_handle_bluetooth(last, bluetooth.BluetoothChange.ADVERTISEMENT)
        self._unsub_dst = async_track_time_interval(
            self.hass, self._async_check_dst, timedelta(hours=1), name=f"{DOMAIN} DST {self.mac}"
        )

    @callback
    def async_stop(self) -> None:
        """Stop listening."""
        if self._unsub_ble:
            self._unsub_ble()
            self._unsub_ble = None
        if self._unsub_dst:
            self._unsub_dst()
            self._unsub_dst = None

    @callback
    def _async_handle_bluetooth(
        self, service_info: bluetooth.BluetoothServiceInfoBleak, change: bluetooth.BluetoothChange
    ) -> None:
        data = service_info.service_data.get(SERVICE_FE95)
        if not data:
            return
        try:
            beacon = parse_mibeacon(data, service_info.address, self.beaconkey)
        except MiBeaconKeyError as err:
            self.state.beacon_key_ok = False
            if not self._logged_bad_key:
                _LOGGER.warning(
                    "%s: can not decrypt advertisement (%s). Check the beacon key", self.mac, err
                )
                self._logged_bad_key = True
            return
        except MiBeaconError as err:
            _LOGGER.debug("%s: ignored advertisement: %s", self.mac, err)
            return
        self.state.rssi = service_info.rssi
        if not beacon.has_values:
            return
        if beacon.encrypted:
            self.state.beacon_key_ok = True
        if beacon.power is not None:
            self.state.power = beacon.power
        if beacon.tablet is not None:
            self.state.tablet = beacon.tablet
        if beacon.battery is not None:
            self.state.battery = beacon.battery
        self.state.last_ble = dt_util.utcnow()
        self.state.source = SOURCE_BLE
        self.async_set_updated_data(self.state)

    # ---------------------------------------------------------------- cloud
    async def _async_update_data(self) -> WX08ZMState:
        # The repellent only advertises switch/tablet (object 0x1005) when they
        # change, so ask the cloud while they are still unknown.
        missing = self.state.power is None or self.state.tablet is None
        if self.cloud and self.did and (not self.ble_fresh or missing):
            await self.async_cloud_refresh(raise_on_error=False)
        return self.state

    async def async_cloud_refresh(self, raise_on_error: bool = True) -> None:
        """Read the state stored in the Xiaomi cloud (reported by a hub/app)."""
        if not self.cloud or not self.did:
            if raise_on_error:
                raise HomeAssistantError("Xiaomi cloud is not configured for this device")
            return
        try:
            values = await self.cloud.get_props(self.did, [SPEC_POWER, SPEC_TABLET, SPEC_BATTERY])
            self.state.cloud_online = await self.cloud.is_device_online(self.did)
        except XiaomiCloudError as err:
            self._handle_cloud_error(err)
            if raise_on_error:
                raise HomeAssistantError(f"Xiaomi cloud error: {err}") from err
            return
        if SPEC_POWER in values:
            self.state.power = bool(values[SPEC_POWER])
        if SPEC_TABLET in values:
            self.state.tablet = int(values[SPEC_TABLET])
        if SPEC_BATTERY in values:
            self.state.battery = int(values[SPEC_BATTERY])
        self.state.last_cloud = dt_util.utcnow()
        if not self.ble_fresh:
            self.state.source = SOURCE_CLOUD
        self.async_update_listeners()

    @callback
    def _handle_cloud_error(self, err: XiaomiCloudError) -> None:
        self.state.last_error = str(err)
        _LOGGER.debug("%s: cloud error: %s", self.mac, err)
        if isinstance(err, XiaomiCloudAuthError):
            # passToken no longer valid: ask the user to log in again
            self.config_entry.async_start_reauth(self.hass)

    # ------------------------------------------------------------- BLE GATT
    @asynccontextmanager
    async def ble_session(self, login: bool = True):
        """Connect (adapter or ESPHome proxy) and optionally log in."""
        async with self._ble_lock:
            ble_device = bluetooth.async_ble_device_from_address(
                self.hass, self.mac, connectable=True
            )
            if ble_device is None:
                raise BleError(
                    "The device is not in range of any connectable Bluetooth adapter or proxy"
                )
            client = await establish_connection(
                BleakClientWithServiceCache,
                ble_device,
                f"WX08ZM {self.mac}",
                max_attempts=3,
                ble_device_callback=lambda: (
                    bluetooth.async_ble_device_from_address(self.hass, self.mac, connectable=True)
                    or ble_device
                ),
            )
            try:
                session: LegacySession | None = None
                if login:
                    if not self.token:
                        raise BleError("No BLE token configured (needed for Bluetooth control)")
                    session = await legacy_login(client, self.token)
                    if session.firmware:
                        self.state.firmware = session.firmware
                    try:  # schedules run on the device clock (UTC), like Mi Home
                        await sync_clock(client, int(dt_util.utcnow().timestamp()))
                    except Exception as err:  # noqa: BLE001 - best effort
                        _LOGGER.debug("%s: could not set the clock: %s", self.mac, err)
                yield client, session
            finally:
                await client.disconnect()

    async def async_ble_discover(self) -> list[dict[str, Any]]:
        """Log in and dump the full GATT table (for protocol mapping)."""
        try:
            async with self.ble_session(login=bool(self.token)) as (client, session):
                services = await dump_gatt(client, session)
        except Exception as err:
            raise HomeAssistantError(f"Bluetooth discovery failed: {err}") from err
        self.state.gatt = [asdict(s) for s in services]
        self.async_update_listeners()
        return self.state.gatt

    async def async_ble_write(
        self,
        characteristic: str,
        payload: bytes,
        encrypt: bool,
        login: bool = True,
        service: str | None = None,
    ) -> None:
        """Write raw bytes to a characteristic (advanced/testing)."""
        try:
            async with self.ble_session(login=login or encrypt) as (client, session):
                await write_payload(
                    client, session, characteristic, payload, encrypt, service=service
                )
        except Exception as err:
            raise HomeAssistantError(f"Bluetooth write failed: {err}") from err

    # -------------------------------------------------------------- control
    async def async_set_power(self, on: bool) -> None:
        """Turn the repellent on/off using the best available path."""
        mode = self.options.get(OPT_CONTROL_MODE, CONTROL_AUTO)
        errors: list[str] = []

        if mode in (CONTROL_AUTO, CONTROL_BLE):
            if self.ble_power_configured:
                opts = self.options
                try:
                    async with self.ble_session() as (client, session):
                        if self.ble_custom_command:
                            payload = (
                                _hex(opts[OPT_BLE_POWER_ON] if on else opts[OPT_BLE_POWER_OFF])
                                or b""
                            )
                            await write_payload(
                                client,
                                session,
                                opts[OPT_BLE_POWER_CHAR],
                                payload,
                                bool(opts.get(OPT_BLE_ENCRYPT, True)),
                            )
                            self._set_optimistic(on)
                            return
                        status = await set_power(client, on)
                    self._apply_zimi_status(status)
                    if status.power is not None and status.power != on:
                        raise BleError("the device did not change state")
                    return
                except Exception as err:  # noqa: BLE001
                    errors.append(f"Bluetooth: {err}")
                    _LOGGER.warning("%s: Bluetooth power command failed: %s", self.mac, err)
            else:
                errors.append("Bluetooth: no BLE token configured")
            if mode == CONTROL_BLE:
                raise HomeAssistantError("; ".join(errors))

        if mode in (CONTROL_AUTO, CONTROL_CLOUD):
            if self.cloud and self.did:
                try:
                    await self.cloud.set_prop(self.did, *SPEC_POWER, on)
                    self._set_optimistic(on)
                    return
                except XiaomiCloudError as err:
                    self._handle_cloud_error(err)
                    errors.append(f"Xiaomi cloud/hub: {err}")
            else:
                errors.append("Xiaomi cloud: not configured")

        self.state.last_error = "; ".join(errors)
        self.async_update_listeners()
        raise HomeAssistantError(self.state.last_error)

    @callback
    def _apply_zimi_status(self, status: ZimiStatus) -> None:
        """Store the state read over a GATT connection."""
        if status.power is not None:
            self.state.power = status.power
        if status.tablet is not None:
            self.state.tablet = status.tablet
        if status.battery is not None:
            self.state.battery = status.battery
        if status.power_status is not None:
            self.state.power_status = status.power_status
            self.state.schedule_delay = status.delay
        # read back over Bluetooth: as good as an advertisement
        self.state.last_ble = dt_util.utcnow()
        self.state.source = SOURCE_BLE
        self.state.last_error = None
        self.async_update_listeners()

    async def async_ble_read(self) -> ZimiStatus:
        """Connect, log in and read power/battery/tablet."""
        try:
            async with self.ble_session() as (client, _session):
                status = await read_status(client)
        except Exception as err:
            raise HomeAssistantError(f"Bluetooth read failed: {err}") from err
        self._apply_zimi_status(status)
        return status

    # ------------------------------------------------------------ schedules
    # The device stores schedules in UTC (like the Mi Home plugin). The UTC
    # offset used to write them is remembered per device; when it changes
    # (daylight saving time) every schedule is written again with the same
    # local times.
    @staticmethod
    def _utc_offset() -> int:
        offset = dt_util.now().utcoffset()
        return int(offset.total_seconds() // 60) if offset else 0

    @property
    def schedule_offset(self) -> int | None:
        """UTC offset (minutes) the schedules in the device were written with."""
        value = self.device.get(CONF_SCHEDULE_OFFSET)
        return int(value) if value is not None else None

    @property
    def dst_adjust_pending(self) -> bool:
        """True when the schedules must be moved to the current UTC offset."""
        return (
            bool(self.options.get(OPT_DST_ADJUST, True))
            and self.schedule_offset is not None
            and self.schedule_offset != self._utc_offset()
        )

    @callback
    def _save_schedule_offset(self, offset: int) -> None:
        if self.schedule_offset == offset:
            return
        entry = self.config_entry
        devices = {mac: dict(dev) for mac, dev in entry.data.get(CONF_DEVICES, {}).items()}
        if self.mac not in devices:
            return
        devices[self.mac][CONF_SCHEDULE_OFFSET] = offset
        self.hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_DEVICES: devices}
        )

    @callback
    def _store_timers(self, timers: list[DeviceTimer], offset: int) -> list[dict[str, Any]]:
        schedules = [
            sched.as_dict() for t in timers if (sched := from_device(t, offset)) is not None
        ]
        self.state.schedules = schedules
        self.state.schedules_read = dt_util.utcnow()
        self._save_schedule_offset(offset)
        self.async_update_listeners()
        return schedules

    async def _async_align_timers(self, client: Any) -> tuple[list[DeviceTimer], int]:
        """Read the slots and, after a DST change, rewrite them for the current offset.

        Returns the slots and the offset they are now stored with.
        """
        timers = await read_timers(client)
        current = self._utc_offset()
        stored = self.schedule_offset
        if stored is None or stored == current:
            return timers, current
        if not self.options.get(OPT_DST_ADJUST, True):
            return timers, current  # like Mi Home: no adjustment
        for timer in timers:
            if not timer.empty:
                await write_timer(client, reoffset(timer, stored, current))
        _LOGGER.info(
            "%s: schedules moved from UTC%+d min to UTC%+d min (daylight saving time)",
            self.mac,
            stored,
            current,
        )
        return await read_timers(client), current

    async def async_read_schedules(self) -> list[dict[str, Any]]:
        """Read the schedules stored in the device (adjusting them after DST)."""
        try:
            async with self.ble_session() as (client, _session):
                timers, offset = await self._async_align_timers(client)
        except Exception as err:
            raise HomeAssistantError(f"Could not read the schedules: {err}") from err
        return self._store_timers(timers, offset)

    async def async_set_schedule(self, schedule: Schedule) -> list[dict[str, Any]]:
        """Create or replace one schedule (slot 0-9, 10 = button schedule)."""
        if not 0 <= schedule.slot <= BUTTON_SLOT:
            raise HomeAssistantError(f"Schedule slot must be 0-{BUTTON_SLOT}")
        return await self._async_write_timer(schedule.slot, schedule)

    async def async_delete_schedule(self, slot: int) -> list[dict[str, Any]]:
        """Delete one schedule."""
        if not 0 <= slot <= BUTTON_SLOT:
            raise HomeAssistantError(f"Schedule slot must be 0-{BUTTON_SLOT}")
        return await self._async_write_timer(slot, None)

    async def async_free_slot(self) -> int:
        """First empty app slot (reads the device when the list is unknown)."""
        schedules = self.state.schedules
        if schedules is None:
            schedules = await self.async_read_schedules()
        used = {s["slot"] for s in schedules}
        for slot in range(APP_SLOTS):
            if slot not in used:
                return slot
        raise HomeAssistantError(f"All {APP_SLOTS} schedules are in use")

    async def _async_write_timer(
        self, slot: int, schedule: Schedule | None
    ) -> list[dict[str, Any]]:
        try:
            async with self.ble_session() as (client, _session):
                # first bring the other slots to the current offset, so all of
                # them are stored with the same one
                _timers, offset = await self._async_align_timers(client)
                timer = to_device(schedule, offset) if schedule else DeviceTimer(slot)
                await write_timer(client, timer)
                timers = await read_timers(client)
        except Exception as err:
            raise HomeAssistantError(f"Could not save the schedule: {err}") from err
        return self._store_timers(timers, offset)

    async def _async_check_dst(self, _now: datetime | None = None) -> None:
        """Hourly: rewrite the schedules after a daylight saving change."""
        if not self.dst_adjust_pending or not self.token:
            return
        try:
            await self.async_read_schedules()
        except HomeAssistantError as err:
            # out of range or busy: try again at the next check
            _LOGGER.debug("%s: daylight saving adjustment pending: %s", self.mac, err)

    @callback
    def _set_optimistic(self, on: bool) -> None:
        self.state.power = on
        self.state.source = SOURCE_COMMAND
        self.state.last_error = None
        self.async_update_listeners()

    # --------------------------------------------------------------- plugin
    async def async_fetch_plugin(self) -> str:
        """Download the official Mi Home plugin of the device for analysis."""
        if not self.cloud:
            raise HomeAssistantError("Xiaomi cloud is not configured for this device")
        try:
            info = await self.cloud.fetch_plugin(MODEL)
        except XiaomiCloudError as err:
            self._handle_cloud_error(err)
            raise HomeAssistantError(f"fetch_plugin failed: {err}") from err
        urls = sorted(set(_find_urls(info)))
        target = Path(self.hass.config.path(DOMAIN, "plugin"))
        session = async_get_clientsession(self.hass)
        files: list[tuple[str, bytes]] = []
        for url in urls:
            try:
                async with session.get(url) as resp:
                    if resp.status == 200:
                        files.append((url, await resp.read()))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not download %s: %s", url, err)
        return await self.hass.async_add_executor_job(_store_plugin, target, info, files)


def _find_urls(obj: Any) -> list[str]:
    found: list[str] = []
    if isinstance(obj, dict):
        for value in obj.values():
            found.extend(_find_urls(value))
    elif isinstance(obj, list):
        for value in obj:
            found.extend(_find_urls(value))
    elif (
        isinstance(obj, str)
        and obj.startswith("http")
        and ("download" in obj or obj.split("?")[0].endswith((".zip", ".mpk", ".apk")))
    ):
        found.append(obj)
    return found


def _store_plugin(target: Path, info: Any, files: list[tuple[str, bytes]]) -> str:
    target.mkdir(parents=True, exist_ok=True)
    (target / "fetch_plugin.json").write_text(json.dumps(info, indent=2, ensure_ascii=False))
    for idx, (_url, content) in enumerate(files):
        archive = target / f"plugin_{idx}.zip"
        archive.write_bytes(content)
        try:
            with zipfile.ZipFile(archive) as zf:
                zf.extractall(target / f"plugin_{idx}")
        except zipfile.BadZipFile:
            pass
    return str(target)
