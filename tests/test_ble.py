"""Legacy BLE login against a simulated device."""

import asyncio
import os

import pytest

from wx08zm.ble import (
    BleAuthError,
    build_power,
    legacy_login,
    parse_power,
    read_status,
    set_power,
    write_payload,
)
from wx08zm.const import (
    CHAR_AUTH,
    CHAR_AUTH_INIT,
    CHAR_ZIMI_LEFT,
    CHAR_ZIMI_POWER,
    LEGACY_LOGIN_CONFIRM,
    LEGACY_LOGIN_EXPECTED,
    LEGACY_LOGIN_START,
    SERVICE_FE95,
    SERVICE_ZIMI,
)
from wx08zm.crypto import int_le, rc4

TOKEN = bytes.fromhex("0123456789abcdef01234567")


class FakeDevice:
    """Simulates the device side of the Mi legacy login."""

    def __init__(self, token: bytes) -> None:
        self.token = token
        self.callback = None
        self.session = None
        self.writes = []

    async def start_notify(self, char, callback):
        assert char == CHAR_AUTH
        self.callback = callback

    async def stop_notify(self, char):
        self.callback = None

    async def read_gatt_char(self, char):
        return bytearray(b"1.0.0_0001\x00")

    async def write_gatt_char(self, char, data, response=None):
        self.writes.append((char, bytes(data)))
        loop = asyncio.get_running_loop()
        if char == CHAR_AUTH_INIT:
            assert bytes(data) == int_le(LEGACY_LOGIN_START)
            nonce = os.urandom(4)
            c = rc4(self.token, nonce)
            s = bytearray(self.token)
            for i in range(4):
                s[i] ^= c[i]
            self.session = bytes(s)
            loop.call_soon(self.callback, char, bytearray(nonce))
        elif char == CHAR_AUTH:
            if rc4(self.session, bytes(data)) == int_le(LEGACY_LOGIN_CONFIRM):
                loop.call_soon(
                    self.callback, char, bytearray(rc4(self.session, int_le(LEGACY_LOGIN_EXPECTED)))
                )
            else:
                loop.call_soon(self.callback, char, bytearray(b"\x00\x00\x00\x00"))


@pytest.mark.asyncio
async def test_login_ok():
    dev = FakeDevice(TOKEN)
    session = await legacy_login(dev, TOKEN)
    assert session.firmware == "1.0.0_0001"
    assert session.session_key[4:] == TOKEN[4:]


@pytest.mark.asyncio
async def test_login_wrong_token():
    dev = FakeDevice(TOKEN)
    with pytest.raises(BleAuthError):
        await legacy_login(dev, bytes(12))


@pytest.mark.asyncio
async def test_encrypted_write():
    dev = FakeDevice(TOKEN)
    session = await legacy_login(dev, TOKEN)
    await write_payload(dev, session, "0000aaaa-0000-1000-8000-00805f9b34fb", b"\x01", True)
    assert dev.writes[-1] == ("0000aaaa-0000-1000-8000-00805f9b34fb", rc4(TOKEN, b"\x01"))


class FakeChar:
    def __init__(self, service, uuid, properties):
        self.service_uuid = service
        self.uuid = uuid
        self.properties = properties


class FakeService:
    def __init__(self, uuid, chars):
        self.uuid = uuid
        self.characteristics = [FakeChar(uuid, c, p) for c, p in chars]

    def get_characteristic(self, uuid):
        return next((c for c in self.characteristics if c.uuid == uuid), None)


class FakeServices:
    def __init__(self, services):
        self._services = services

    def get_service(self, uuid):
        return next((s for s in self._services if s.uuid == uuid), None)


class FakeRepellent(FakeDevice):
    """Device with 0x0001 both in FE95 (auth) and in FE01 (power), like the real one."""

    def __init__(self, token, power=b"\x00\x1e\x00", left=b"\x61\x25\x00"):
        super().__init__(token)
        self.power = bytearray(power)
        self.left = bytes(left)
        self.services = FakeServices(
            [
                FakeService(
                    SERVICE_FE95,
                    [(CHAR_AUTH, ["write", "notify"]), (CHAR_AUTH_INIT, ["write"])],
                ),
                FakeService(
                    SERVICE_ZIMI,
                    [
                        (CHAR_ZIMI_POWER, ["read", "write", "notify"]),
                        (CHAR_ZIMI_LEFT, ["read", "notify"]),
                    ],
                ),
            ]
        )

    async def start_notify(self, char, callback):
        assert char.service_uuid == SERVICE_FE95 and char.uuid == CHAR_AUTH
        self.callback = callback

    async def read_gatt_char(self, char):
        if getattr(char, "service_uuid", None) == SERVICE_ZIMI:
            return bytearray(self.power if char.uuid == CHAR_ZIMI_POWER else self.left)
        raise RuntimeError("not readable")

    async def write_gatt_char(self, char, data, response=None):
        if char.service_uuid == SERVICE_ZIMI:
            self.writes.append((char.uuid, bytes(data)))
            self.power = bytearray(data)
            return
        await super().write_gatt_char(char.uuid, data, response)


def test_power_payload():
    assert build_power(True, 30) == bytes.fromhex("011e00")
    assert build_power(False, 0) == bytes.fromhex("000000")
    assert parse_power(bytes.fromhex("030a01")) == (3, 0x010A)


@pytest.mark.asyncio
async def test_set_power_on_repellent():
    dev = FakeRepellent(TOKEN)
    session = await legacy_login(dev, TOKEN)
    assert session.firmware is None
    status = await set_power(dev, True)
    # keeps the delay read from the device, plain (not encrypted) write
    assert dev.writes[-1] == (CHAR_ZIMI_POWER, bytes.fromhex("011e00"))
    assert status.power is True and status.tablet == 0x25 and status.battery == 0x61
    status = await set_power(dev, False)
    assert dev.writes[-1] == (CHAR_ZIMI_POWER, bytes.fromhex("001e00"))
    assert status.power is False


@pytest.mark.asyncio
async def test_read_status_on_value_3():
    dev = FakeRepellent(TOKEN, power=b"\x03\x00\x00")
    assert (await read_status(dev)).power is True
