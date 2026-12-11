"""Legacy BLE login against a simulated device."""

import asyncio
import os

import pytest

from wx08zm.ble import BleAuthError, legacy_login, write_payload
from wx08zm.const import (
    CHAR_AUTH,
    CHAR_AUTH_INIT,
    LEGACY_LOGIN_CONFIRM,
    LEGACY_LOGIN_EXPECTED,
    LEGACY_LOGIN_START,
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
