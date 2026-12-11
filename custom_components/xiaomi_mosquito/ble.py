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
from collections.abc import Callable
from dataclasses import dataclass, field
import logging
from typing import Any, Protocol

from .const import (
    CHAR_AUTH,
    CHAR_AUTH_INIT,
    CHAR_FIRMWARE,
    LEGACY_LOGIN_CONFIRM,
    LEGACY_LOGIN_EXPECTED,
    LEGACY_LOGIN_START,
)
from .crypto import int_le, rc4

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

    queue: asyncio.Queue[bytes] = asyncio.Queue()

    def _on_notify(_sender: Any, data: bytearray) -> None:
        queue.put_nowait(bytes(data))

    await client.start_notify(CHAR_AUTH, _on_notify)
    try:
        await client.write_gatt_char(CHAR_AUTH_INIT, int_le(LEGACY_LOGIN_START), True)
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
            CHAR_AUTH, rc4(session_key, int_le(LEGACY_LOGIN_CONFIRM)), True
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
        try:
            await client.stop_notify(CHAR_AUTH)
        except Exception:  # noqa: BLE001 - best effort
            pass

    firmware: str | None = None
    try:
        raw = await client.read_gatt_char(CHAR_FIRMWARE)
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
) -> None:
    """Write an application payload to a characteristic."""
    data = payload
    if encrypt:
        if session is None:
            raise BleError("Encrypted write requested but there is no session")
        data = session.encrypt(payload)
    await client.write_gatt_char(characteristic, data, response)
