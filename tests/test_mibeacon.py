"""MiBeacon parsing."""

import pytest
from Cryptodome.Cipher import AES

from wx08zm.crypto import normalize_beaconkey
from wx08zm.mibeacon import MiBeaconKeyError, is_wx08zm, parse_mibeacon

MAC = "A4:C1:38:11:22:33"
KEY = bytes.fromhex("b853075158487ca39a5b5ea9")


def build_legacy_frame(objects: bytes, counter: int = 7, key: bytes = KEY) -> bytes:
    """Build an encrypted MiBeacon v3 frame like the WX08ZM sends."""
    frctrl = (3 << 12) | (1 << 6) | (1 << 4) | (1 << 3)  # v3, object, mac, encrypted
    mac_rev = bytes.fromhex(MAC.replace(":", ""))[::-1]
    header = frctrl.to_bytes(2, "little") + (0x040A).to_bytes(2, "little") + bytes([counter])
    ext_cnt = bytes.fromhex("010203")
    nonce = header + ext_cnt + mac_rev[:-1]
    cipher = AES.new(normalize_beaconkey(key), AES.MODE_CCM, nonce=nonce, mac_len=4)
    cipher.update(b"\x11")
    enc, tag = cipher.encrypt_and_digest(objects)
    return header + mac_rev + enc + ext_cnt + tag[-1:]


def test_parse_power_and_tablet():
    frame = build_legacy_frame(bytes.fromhex("051002") + bytes([1, 64]))
    assert is_wx08zm(frame)
    beacon = parse_mibeacon(frame, MAC, KEY)
    assert beacon.encrypted
    assert beacon.power is True
    assert beacon.tablet == 64


def test_parse_battery():
    frame = build_legacy_frame(bytes.fromhex("0a1001") + bytes([88]))
    beacon = parse_mibeacon(frame, MAC, KEY)
    assert beacon.battery == 88
    assert beacon.power is None


def test_wrong_key_detected():
    frame = build_legacy_frame(bytes.fromhex("051002") + bytes([0, 30]))
    with pytest.raises(MiBeaconKeyError):
        for i in range(10):
            parse_mibeacon(frame, MAC, bytes([i]) * 12)


def test_missing_key():
    frame = build_legacy_frame(bytes.fromhex("051002") + bytes([0, 30]))
    with pytest.raises(MiBeaconKeyError):
        parse_mibeacon(frame, MAC, None)


def test_unencrypted():
    frctrl = (2 << 12) | (1 << 6)
    frame = (
        frctrl.to_bytes(2, "little")
        + (0x040A).to_bytes(2, "little")
        + b"\x01"
        + bytes.fromhex("05100200")
        + b"\x55"
    )
    beacon = parse_mibeacon(frame, MAC, None)
    assert beacon.power is False
    assert beacon.tablet == 0x55
