"""Diagnostics (keys redacted)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import WX08ZMConfigEntry
from .const import (
    CONF_BEACONKEY,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_SESSION,
    CONF_CLOUD_USERNAME,
    CONF_DEVICE_ID,
    CONF_TOKEN,
)

TO_REDACT = {
    CONF_BEACONKEY,
    CONF_CLOUD_PASSWORD,
    CONF_CLOUD_SESSION,
    CONF_CLOUD_USERNAME,
    CONF_DEVICE_ID,
    CONF_TOKEN,
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: WX08ZMConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "options": dict(entry.options),
        "state": asdict(coordinator.state),
        "available": coordinator.available,
        "ble_fresh": coordinator.ble_fresh,
        "has_token": bool(coordinator.token),
        "has_beaconkey": bool(coordinator.beaconkey),
        "cloud": bool(coordinator.cloud),
    }
