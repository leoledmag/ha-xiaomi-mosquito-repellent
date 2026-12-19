"""Compatible devices of a Xiaomi account."""

from __future__ import annotations

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant

from .cloud import XiaomiCloud
from .const import (
    CONF_BEACONKEY,
    CONF_DEVICES,
    CONF_DID,
    CONF_NAME,
    CONF_TOKEN,
    DOMAIN,
    SUPPORTED_MODELS,
)
from .exceptions import XiaomiCloudAuthError, XiaomiCloudError

_LOGGER = logging.getLogger(__name__)

MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


def norm_mac(mac: str) -> str:
    """AA:BB:CC:DD:EE:FF from any common notation."""
    mac = (mac or "").strip().upper().replace("-", ":")
    if ":" not in mac and len(mac) == 12:
        mac = ":".join(mac[i : i + 2] for i in range(0, 12, 2))
    return mac


def norm_hex(value: str | None) -> str:
    """Lower case hex without separators."""
    return (value or "").strip().lower().replace(" ", "").replace(":", "")


def account_unique_id(user_id: str, region: str | None) -> str:
    """Unique id of a Xiaomi account entry."""
    return f"account_{user_id}_{region or 'cn'}"


def configured_macs(hass: HomeAssistant, exclude_entry_id: str | None = None) -> set[str]:
    """MACs already handled by any entry of this integration."""
    macs: set[str] = set()
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != exclude_entry_id:
            macs.update(entry.data.get(CONF_DEVICES, {}))
    return macs


async def async_account_devices(cloud: XiaomiCloud) -> dict[str, dict[str, Any]]:
    """Compatible devices of the account: {mac: {did, token, name}} (no beacon key yet)."""
    found: dict[str, dict[str, Any]] = {}
    for dev in await cloud.get_devices():
        if dev.get("model") not in SUPPORTED_MODELS:
            continue
        mac = norm_mac(dev.get("mac") or "")
        if not MAC_RE.match(mac):
            _LOGGER.debug("Skipping %s: no valid MAC", dev.get("did"))
            continue
        found[mac] = {
            CONF_DID: str(dev["did"]),
            CONF_TOKEN: norm_hex(dev.get("token")),
            CONF_NAME: dev.get("name") or f"WX08ZM {mac[-5:]}",
        }
    return found


async def async_complete_keys(
    cloud: XiaomiCloud, devices: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    """Add the beacon key to each device (kept empty when Xiaomi does not give it)."""
    for mac, dev in devices.items():
        if dev.get(CONF_BEACONKEY):
            continue
        try:
            dev[CONF_BEACONKEY] = norm_hex(await cloud.get_beaconkey(dev[CONF_DID]))
        except XiaomiCloudAuthError:
            raise
        except XiaomiCloudError as err:
            _LOGGER.warning("%s: could not get the beacon key: %s", mac, err)
            dev[CONF_BEACONKEY] = ""
    return devices
