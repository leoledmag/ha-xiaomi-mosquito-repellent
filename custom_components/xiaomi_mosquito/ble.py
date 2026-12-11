"""Active Bluetooth (GATT) client for the WX08ZM.

Implements the Mi BLE *legacy* login used by Mi Home for devices with
``bt_is_secure = 0`` such as ``zimi.mosq.v1``. The flow was taken from the
Mi Home 11.10.701 APK (class ``_m_j.rh2``):

1. enable notifications on characteristic 0x0001 (service 0xFE95)
2. write ``0xCD43BC00`` (LE) to 0x0010
3. device notifies ``n`` bytes on 0x0001.  ``c = RC4(token, n)`` and the
   session key is the token with its first 4 bytes XOR'ed with ``c[0:4]``
4. write ``RC4(session, 0x93BFAC09 LE)`` to 0x0001
5. device notifies ``m``; login is OK when ``RC4(session, m)[0:4]`` equals
   ``0x369A58C9`` (LE)

The token is the 12 byte device token stored in the Xiaomi cloud device list
(``Device.getToken()`` is copied to the BLE cache by Mi Home).

This module never performs the *registration* flow: that would generate a new
token and unbind the device from the Xiaomi account.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from .const import (
    CHAR_AUTH,
    CHAR_AUTH_INIT,
    CHAR_FIRMWARE,
    CHAR_ZIMI_CLOCK,
    CHAR_ZIMI_LEFT,
    CHAR_ZIMI_POWER,
    CHAR_ZIMI_TIMER,
    CHAR_ZIMI_TIMER_ID,
    CHAR_ZIMI_TIMER_INDEX,
    LEGACY_LOGIN_CONFIRM,
    LEGACY_LOGIN_EXPECTED,
    LEGACY_LOGIN_START,
    POWER_ON_VALUES,
    SERVICE_FE95,
    SERVICE_ZIMI,
)
from .crypto import int_le, rc4
from .timers import EMPTY, TIMER_SLOTS, DeviceTimer

_LOGGER = logging.getLogger(__name__)

NOTIFY_TIMEOUT = 15.0  # same timeout as Mi Home


class BleError(Exception):
    """Generic BLE failure."""


class BleAuthError(BleError):
    """The device rejected the token."""


class GattClient(Protocol):
    """Subset of :class:`bleak.BleakClient` used here (eases testing)."""

    async def start_notify(self, char: Any, callback: Callable[..., Any]) -> None: ...
    async def stop_notify(self, char: Any) -> None: ...
    async def write_gatt_char(
        self, char: Any, data: bytes, response: bool | None = None
    ) -> None: ...
    async def read_gatt_char(self, char: Any) -> bytearray: ...


def find_char(client: Any, service_uuid: str, char_uuid: str) -> Any:
    """Return a characteristic looked up inside one service.

    The WX08ZM has characteristic 0x0001 both in the Xiaomi service (0xFE95)
    and in the Zimi service (0xFE01), so a bare UUID is ambiguous for bleak.
    Clients without a service table (tests) get the UUID back.
    """
    services = getattr(client, "services", None)
    if services is None or not hasattr(services, "get_service"):
        return char_uuid
    service = services.get_service(service_uuid)
    if service is None:
        raise BleError(f"Service {service_uuid} not found")
    char = service.get_characteristic(char_uuid)
    if char is None:
        raise BleError(f"Characteristic {char_uuid} not found in {service_uuid}")
    return char


@dataclass
class LegacySession:
    """State of an authenticated legacy session."""

    token: bytes
    session_key: bytes
    firmware: str | None = None

    def encrypt(self, payload: bytes) -> bytes:
        """Encrypt an application payload like Mi Home's encryptMessage (RC4/token)."""
        return rc4(self.token, payload)

    def decrypt(self, payload: bytes) -> bytes:
        """Decrypt an application payload."""
        return rc4(self.token, payload)


async def legacy_login(client: GattClient, token: bytes) -> LegacySession:
    """Run the legacy Mi BLE login on an already connected client."""
    if len(token) != 12:
        raise BleAuthError("The BLE token must be 12 bytes (24 hex characters)")

    char_auth = find_char(client, SERVICE_FE95, CHAR_AUTH)
    char_init = find_char(client, SERVICE_FE95, CHAR_AUTH_INIT)
    queue: asyncio.Queue[bytes] = asyncio.Queue()

    def _on_notify(_sender: Any, data: bytearray) -> None:
        queue.put_nowait(bytes(data))

    await client.start_notify(char_auth, _on_notify)
    try:
        await client.write_gatt_char(char_init, int_le(LEGACY_LOGIN_START), True)
        try:
            challenge = await asyncio.wait_for(queue.get(), NOTIFY_TIMEOUT)
        except TimeoutError as err:
            raise BleAuthError("Timeout waiting for login challenge") from err
        if len(challenge) < 4:
            raise BleAuthError("Invalid login challenge")

        cipher = rc4(token, challenge)
        session = bytearray(token)
        for i in range(4):
            session[i] ^= cipher[i]
        session_key = bytes(session)

        await client.write_gatt_char(
            char_auth, rc4(session_key, int_le(LEGACY_LOGIN_CONFIRM)), True
        )
        try:
            answer = await asyncio.wait_for(queue.get(), NOTIFY_TIMEOUT)
        except TimeoutError as err:
            raise BleAuthError("Timeout waiting for login confirmation") from err
        if rc4(session_key, answer)[0:4] != int_le(LEGACY_LOGIN_EXPECTED):
            raise BleAuthError(
                "The device rejected the token (is it still bound to this Xiaomi account?)"
            )
    finally:
        with contextlib.suppress(Exception):  # best effort
            await client.stop_notify(char_auth)

    firmware: str | None = None
    try:
        raw = await client.read_gatt_char(find_char(client, SERVICE_FE95, CHAR_FIRMWARE))
        firmware = bytes(raw).split(b"\x00")[0].decode("ascii", "ignore") or None
    except Exception:  # noqa: BLE001 - optional characteristic
        firmware = None
    _LOGGER.debug("Legacy login OK, firmware %s", firmware)
    return LegacySession(token=token, session_key=session_key, firmware=firmware)


@dataclass
class GattCharacteristicInfo:
    """One characteristic of the GATT table."""

    uuid: str
    handle: int
    properties: list[str]
    value: str | None = None
    decrypted: str | None = None
    error: str | None = None


@dataclass
class GattServiceInfo:
    """One service of the GATT table."""

    uuid: str
    characteristics: list[GattCharacteristicInfo] = field(default_factory=list)


async def dump_gatt(client: Any, session: LegacySession | None) -> list[GattServiceInfo]:
    """Read every readable characteristic (used to map the device protocol)."""
    result: list[GattServiceInfo] = []
    for service in client.services:
        info = GattServiceInfo(uuid=str(service.uuid))
        for char in service.characteristics:
            cinfo = GattCharacteristicInfo(
                uuid=str(char.uuid), handle=char.handle, properties=list(char.properties)
            )
            if "read" in char.properties:
                try:
                    raw = bytes(await client.read_gatt_char(char))
                    cinfo.value = raw.hex()
                    if session and raw:
                        cinfo.decrypted = session.decrypt(raw).hex()
                except Exception as err:  # noqa: BLE001
                    cinfo.error = str(err)
            info.characteristics.append(cinfo)
        result.append(info)
    return result


async def write_payload(
    client: GattClient,
    session: LegacySession | None,
    characteristic: str,
    payload: bytes,
    encrypt: bool,
    response: bool = True,
    service: str | None = None,
) -> None:
    """Write an application payload to a characteristic (optionally of one service)."""
    char: Any = find_char(client, service, characteristic) if service else characteristic
    data = payload
    if encrypt:
        if session is None:
            raise BleError("Encrypted write requested but there is no session")
        data = session.encrypt(payload)
    await client.write_gatt_char(char, data, response)


@dataclass
class ZimiStatus:
    """State read from the Zimi service (0xFE01)."""

    power: bool | None = None
    power_status: int | None = None
    delay: int = 0
    battery: int | None = None
    tablet: int | None = None
    motor: int | None = None


def parse_power(raw: bytes) -> tuple[int, int]:
    """Characteristic FE01/0001: status byte + delay (little endian 16 bit)."""
    if not raw:
        raise BleError("Empty power status")
    delay = int.from_bytes(raw[1:3], "little") if len(raw) >= 3 else 0
    return raw[0], delay


def build_power(on: bool, delay: int = 0) -> bytes:
    """Payload the Mi Home plugin writes to FE01/0001 (plain, not encrypted)."""
    return bytes([1 if on else 0]) + (delay & 0xFFFF).to_bytes(2, "little")


async def read_status(client: GattClient) -> ZimiStatus:
    """Read power and battery/tablet like the Mi Home plugin does."""
    status = ZimiStatus()
    raw = bytes(await client.read_gatt_char(find_char(client, SERVICE_ZIMI, CHAR_ZIMI_POWER)))
    status.power_status, status.delay = parse_power(raw)
    status.power = status.power_status in POWER_ON_VALUES
    try:
        left = bytes(await client.read_gatt_char(find_char(client, SERVICE_ZIMI, CHAR_ZIMI_LEFT)))
    except Exception as err:  # noqa: BLE001 - optional
        _LOGGER.debug("Could not read battery/tablet: %s", err)
    else:
        if len(left) >= 2:
            status.battery, status.tablet = left[0], left[1]
        if len(left) >= 3:
            status.motor = left[2]
    return status


async def set_power(client: GattClient, on: bool) -> ZimiStatus:
    """Turn the repellent on/off (needs a logged in session) and read it back."""
    char = find_char(client, SERVICE_ZIMI, CHAR_ZIMI_POWER)
    delay = 0
    try:
        _, delay = parse_power(bytes(await client.read_gatt_char(char)))
    except Exception as err:  # noqa: BLE001 - keep the default delay
        _LOGGER.debug("Could not read the power status before writing: %s", err)
    payload = build_power(on, delay)
    props = getattr(char, "properties", None)
    response = props is None or "write" in props
    await client.write_gatt_char(char, payload, response)
    try:
        return await read_status(client)
    except Exception as err:  # noqa: BLE001 - the write was accepted
        _LOGGER.debug("Could not read the status after writing: %s", err)
        return ZimiStatus(power=on, power_status=payload[0], delay=delay)


async def _write(client: GattClient, char: Any, data: bytes) -> None:
    props = getattr(char, "properties", None)
    await client.write_gatt_char(char, data, props is None or "write" in props)


async def sync_clock(client: GattClient, unix_time: int) -> None:
    """Set the device clock (the plugin does it on every connection)."""
    await _write(
        client,
        find_char(client, SERVICE_ZIMI, CHAR_ZIMI_CLOCK),
        (unix_time & 0xFFFFFFFF).to_bytes(4, "little"),
    )


async def read_timers(client: GattClient) -> list[DeviceTimer]:
    """Read the 11 schedule slots (empty slots included)."""
    index = bytes(
        await client.read_gatt_char(find_char(client, SERVICE_ZIMI, CHAR_ZIMI_TIMER_INDEX))
    )
    select = find_char(client, SERVICE_ZIMI, CHAR_ZIMI_TIMER_ID)
    content = find_char(client, SERVICE_ZIMI, CHAR_ZIMI_TIMER)
    timers: list[DeviceTimer] = []
    for slot in range(TIMER_SLOTS):
        if slot >= len(index) or index[slot] == EMPTY:
            timers.append(DeviceTimer(slot))
            continue
        await _write(client, select, bytes([slot]))
        timers.append(DeviceTimer.from_bytes(slot, bytes(await client.read_gatt_char(content))))
    return timers


async def write_timer(client: GattClient, timer: DeviceTimer) -> None:
    """Store (or delete, with ``enable = 0xFF``) one schedule slot."""
    if not 0 <= timer.slot < TIMER_SLOTS:
        raise BleError(f"Invalid schedule slot {timer.slot}")
    await _write(client, find_char(client, SERVICE_ZIMI, CHAR_ZIMI_TIMER_ID), bytes([timer.slot]))
    await _write(client, find_char(client, SERVICE_ZIMI, CHAR_ZIMI_TIMER), timer.to_bytes())
