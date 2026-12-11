"""End-to-end tests inside a real Home Assistant core."""

from unittest.mock import AsyncMock, MagicMock, patch

from Cryptodome.Cipher import AES
import pytest

from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError

from custom_components.xiaomi_mosquito.const import DOMAIN, OPT_CONTROL_MODE, SERVICE_FE95
from custom_components.xiaomi_mosquito.crypto import normalize_beaconkey

MAC = "A4:C1:38:11:22:33"
KEY = "b853075158487ca39a5b5ea9"
TOKEN = "0123456789abcdef01234567"


def frame(objects: bytes) -> bytes:
    frctrl = (3 << 12) | (1 << 6) | (1 << 4) | (1 << 3)
    mac_rev = bytes.fromhex(MAC.replace(":", ""))[::-1]
    header = frctrl.to_bytes(2, "little") + (0x040A).to_bytes(2, "little") + b"\x09"
    ext = b"\x00\x00\x01"
    cipher = AES.new(normalize_beaconkey(bytes.fromhex(KEY)), AES.MODE_CCM,
                     nonce=header + ext + mac_rev[:-1], mac_len=4)
    cipher.update(b"\x11")
    enc, tag = cipher.encrypt_and_digest(objects)
    return header + mac_rev + enc + ext + tag[-1:]


def service_info(data: bytes):
    info = MagicMock()
    info.address = MAC
    info.rssi = -60
    info.service_data = {SERVICE_FE95: data}
    return info


@pytest.fixture
def ble_callbacks():
    callbacks = []

    def register(hass, cb, matcher, mode):
        callbacks.append(cb)
        return lambda: None

    with (
        patch.object(bluetooth, "async_register_callback", side_effect=register),
        patch.object(bluetooth, "async_last_service_info", return_value=None),
        patch.object(bluetooth, "async_ble_device_from_address", return_value=None),
        patch(
            "custom_components.xiaomi_mosquito.config_flow.async_discovered_service_info",
            return_value=[],
        ),
    ):
        yield callbacks


async def _manual_entry(hass: HomeAssistant):
    hass.config.components.add("bluetooth_adapters")
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "manual"})
    assert result["step_id"] == "manual"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"mac": MAC.lower(), "token": TOKEN, "beaconkey": KEY}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


async def test_manual_flow_and_beacons(hass: HomeAssistant, ble_callbacks) -> None:
    entry = await _manual_entry(hass)
    assert entry.unique_id == MAC
    assert ble_callbacks, "bluetooth callback not registered"

    ble_callbacks[0](service_info(frame(bytes.fromhex("051002") + bytes([1, 42]))), None)
    ble_callbacks[0](service_info(frame(bytes.fromhex("0a1001") + bytes([77]))), None)
    await hass.async_block_till_done()

    switch = [s for s in hass.states.async_all("switch")]
    assert len(switch) == 1 and switch[0].state == "on"
    sensors = {s.entity_id: s.state for s in hass.states.async_all("sensor")}
    assert "42" in sensors.values()
    assert "77" in sensors.values()
    low = [s for s in hass.states.async_all("binary_sensor") if "tablet" in s.entity_id or "pastilla" in s.entity_id]
    assert low and low[0].state == "off"

    ble_callbacks[0](service_info(frame(bytes.fromhex("051002") + bytes([0, 5]))), None)
    await hass.async_block_till_done()
    assert hass.states.get(switch[0].entity_id).state == "off"
    low = [s for s in hass.states.async_all("binary_sensor") if s.attributes.get("device_class") == "problem"]
    assert low[0].state == "on"

    # No BLE command configured and no cloud -> clear error
    with pytest.raises(HomeAssistantError, match="no power command configured"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": switch[0].entity_id}, blocking=True
        )


async def test_options_and_ble_command(hass: HomeAssistant, ble_callbacks) -> None:
    entry = await _manual_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            OPT_CONTROL_MODE: "ble",
            "cloud_poll_minutes": 5,
            "ble_stale_minutes": 15,
            "tablet_low_threshold": 10,
            "ble_power_characteristic": "0000aaaa-0000-1000-8000-00805f9b34fb",
            "ble_power_on_payload": "01",
            "ble_power_off_payload": "00",
            "ble_encrypt_payload": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    assert coordinator.ble_power_configured

    fake_client = MagicMock()
    fake_client.disconnect = AsyncMock()
    with (
        patch.object(bluetooth, "async_ble_device_from_address", return_value=MagicMock()),
        patch(
            "custom_components.xiaomi_mosquito.coordinator.establish_connection",
            AsyncMock(return_value=fake_client),
        ),
        patch(
            "custom_components.xiaomi_mosquito.coordinator.legacy_login",
            AsyncMock(return_value=MagicMock(firmware="1.0.0")),
        ),
        patch("custom_components.xiaomi_mosquito.coordinator.write_payload", AsyncMock()) as wp,
    ):
        switch = hass.states.async_all("switch")[0].entity_id
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert wp.await_args.args[2] == "0000aaaa-0000-1000-8000-00805f9b34fb"
    assert wp.await_args.args[3] == b"\x01"
    assert hass.states.get(switch).state == "on"


async def test_cloud_flow(hass: HomeAssistant, ble_callbacks) -> None:
    hass.config.components.add("bluetooth_adapters")
    cloud = MagicMock()
    cloud.login = AsyncMock()
    cloud.device_id = "abcdefghijklmnop"
    cloud.auth_data = {"user_id": "1", "ssecurity": "x", "service_token": "y"}
    cloud.get_devices = AsyncMock(
        return_value=[
            {"did": "blt.3.abc", "model": "zimi.mosq.v1", "mac": MAC, "token": TOKEN, "name": "Repelente"},
            {"did": "123", "model": "yeelink.light.x", "mac": "00:11:22:33:44:55"},
        ]
    )
    cloud.get_beaconkey = AsyncMock(return_value=KEY)
    with patch("custom_components.xiaomi_mosquito.config_flow.XiaomiCloud", return_value=cloud):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "cloud"})
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"cloud_username": "u", "cloud_password": "p", "cloud_region": "de"}
        )
        assert result["step_id"] == "select"
        with patch(
            "custom_components.xiaomi_mosquito.coordinator.XiaomiCloud"
        ) as coord_cloud:
            coord_cloud.return_value.get_props = AsyncMock(return_value={(4, 1): True, (2, 1): 80, (3, 1): 90})
            coord_cloud.return_value.is_device_online = AsyncMock(return_value=True)
            coord_cloud.return_value.auth_data = cloud.auth_data
            coord_cloud.return_value.set_prop = AsyncMock(return_value=[{"code": 0}])
            result = await hass.config_entries.flow.async_configure(result["flow_id"], {"did": "blt.3.abc"})
            assert result["type"] is FlowResultType.CREATE_ENTRY
            assert result["data"]["token"] == TOKEN
            assert result["data"]["beaconkey"] == KEY
            await hass.async_block_till_done()
            switch = hass.states.async_all("switch")[0]
            assert switch.state == "on"
            assert switch.attributes["source"] == "cloud"
            # auto mode: BLE not configured -> falls back to cloud set
            await hass.services.async_call("switch", "turn_off", {"entity_id": switch.entity_id}, blocking=True)
            coord_cloud.return_value.set_prop.assert_awaited_with("blt.3.abc", 4, 1, False)
            assert hass.states.get(switch.entity_id).state == "off"


async def test_bluetooth_discovery_filters(hass: HomeAssistant, ble_callbacks) -> None:
    hass.config.components.add("bluetooth_adapters")
    other = MagicMock()
    other.address = "11:22:33:44:55:66"
    other.service_data = {SERVICE_FE95: bytes.fromhex("5020aa01") + b"\x01"}
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=other
    )
    assert result["type"] is FlowResultType.ABORT
    ours = service_info(frame(bytes.fromhex("051002") + bytes([1, 42])))
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_BLUETOOTH}, data=ours
    )
    assert result["type"] is FlowResultType.MENU
