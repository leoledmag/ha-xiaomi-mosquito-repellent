"""MiBeacon (service data 0xFE95) parser for the WX08ZM."""

from __future__ import annotations

from dataclasses import dataclass, field
import logging

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESCCM

from .const import OBJ_BATTERY, OBJ_POWER_TABLET, PRODUCT_ID
from .crypto import aes_ccm_ctr_decrypt, normalize_beaconkey

_LOGGER = logging.getLogger(__name__)


class MiBeaconError(Exception):
    """Raised when an advertisement can not be decoded."""


class MiBeaconKeyError(MiBeaconError):
    """Raised when the advertisement is encrypted and the key is missing/wrong."""


@dataclass(slots=True)
class MiBeacon:
    """Decoded MiBeacon frame."""

    product_id: int
    frame_counter: int
    version: int
    encrypted: bool
    mac: str | None
    objects: dict[int, bytes] = field(default_factory=dict)
    power: bool | None = None
    tablet: int | None = None
    battery: int | None = None

    @property
    def has_values(self) -> bool:
        """Return True when the frame carried any state."""
        return any(v is not None for v in (self.power, self.tablet, self.battery))


def product_id_from_service_data(data: bytes) -> int | None:
    """Return the product id of a MiBeacon frame (no decryption needed)."""
    if len(data) < 5:
        return None
    return data[2] | (data[3] << 8)


def _mac_bytes(mac: str) -> bytes:
    return bytes.fromhex(mac.replace(":", "").replace("-", ""))


def parse_mibeacon(data: bytes, address: str, key: bytes | None) -> MiBeacon:
    """Parse a MiBeacon frame.

    ``address`` is the BLE address reported by the adapter/proxy
    (``AA:BB:CC:DD:EE:FF``). ``key`` is the beacon key from the Xiaomi cloud
    (12 bytes for this legacy device, 16 bytes also accepted).
    """
    if len(data) < 5:
        raise MiBeaconError("frame too short")

    frctrl = data[0] | (data[1] << 8)
    version = frctrl >> 12
    if (frctrl >> 7) & 1:
        raise MiBeaconError("mesh frames are not supported")
    if version < 2:
        raise MiBeaconError(f"unsupported MiBeacon version {version}")

    is_encrypted = bool((frctrl >> 3) & 1)
    has_mac = bool((frctrl >> 4) & 1)
    has_capability = bool((frctrl >> 5) & 1)
    has_object = bool((frctrl >> 6) & 1)

    product_id = data[2] | (data[3] << 8)
    frame_counter = data[4]
    i = 5

    mac = address.upper()
    if has_mac:
        if len(data) < i + 6:
            raise MiBeaconError("frame too short for MAC")
        mac_bytes = data[5:11][::-1]
        mac = ":".join(f"{b:02X}" for b in mac_bytes)
        i += 6
    mac_raw = _mac_bytes(mac)

    if has_capability:
        if len(data) < i + 1:
            raise MiBeaconError("frame too short for capability")
        capability = data[i]
        i += 1
        if capability & 0x20:
            i += 1  # IO capability byte

    beacon = MiBeacon(
        product_id=product_id,
        frame_counter=frame_counter,
        version=version,
        encrypted=is_encrypted,
        mac=mac,
    )
    if not has_object:
        return beacon

    if is_encrypted:
        if not key:
            raise MiBeaconKeyError("advertisement is encrypted and no beacon key is set")
        payload = _decrypt(data, i, mac_raw, key, version)
    else:
        payload = data[i:]

    _parse_objects(beacon, payload, strict=is_encrypted and version <= 3)
    return beacon


def _decrypt(data: bytes, i: int, mac_raw: bytes, key: bytes, version: int) -> bytes:
    if version <= 3:
        # MiBeacon v2/v3 (legacy): AES-CCM, 4 byte truncated tag, the last
        # byte of the frame is not part of the ciphertext.
        if len(data) < i + 7:
            raise MiBeaconError("encrypted frame too short")
        aes_key = normalize_beaconkey(key)
        nonce = data[0:5] + data[-4:-1] + mac_raw[::-1][:-1]
        return aes_ccm_ctr_decrypt(aes_key, nonce, data[i:-4])

    # MiBeacon v4/v5
    if len(key) != 16:
        raise MiBeaconKeyError("MiBeacon v4/v5 needs a 16 byte beacon key")
    if len(data) < i + 9:
        raise MiBeaconError("encrypted frame too short")
    nonce = mac_raw[::-1] + data[2:5] + data[-7:-4]
    try:
        return AESCCM(key, tag_length=4).decrypt(nonce, data[i:-7] + data[-4:], b"\x11")
    except InvalidTag as err:
        raise MiBeaconKeyError("wrong beacon key") from err


def _parse_objects(beacon: MiBeacon, payload: bytes, strict: bool) -> None:
    pos = 0
    while len(payload) >= pos + 3:
        obj_type = payload[pos] | (payload[pos + 1] << 8)
        obj_len = payload[pos + 2]
        end = pos + 3 + obj_len
        if end > len(payload):
            if strict:
                # Legacy frames have no reliable tag, a broken structure is the
                # only hint that the key is wrong.
                raise MiBeaconKeyError("payload structure invalid (wrong beacon key?)")
            break
        value = payload[pos + 3 : end]
        beacon.objects[obj_type] = value
        if obj_type == OBJ_POWER_TABLET and len(value) >= 2:
            if value[0] > 1 or value[1] > 100:
                if strict:
                    raise MiBeaconKeyError("out of range values (wrong beacon key?)")
            else:
                beacon.power = bool(value[0])
                beacon.tablet = value[1]
        elif obj_type == OBJ_BATTERY and len(value) >= 1:
            if value[0] <= 100:
                beacon.battery = value[0]
            elif strict:
                raise MiBeaconKeyError("out of range battery (wrong beacon key?)")
        pos = end


def is_wx08zm(data: bytes) -> bool:
    """Return True when the service data belongs to a WX08ZM."""
    return product_id_from_service_data(data) == PRODUCT_ID
