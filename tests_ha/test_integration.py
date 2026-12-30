"""End-to-end tests inside a real Home Assistant core."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from Cryptodome.Cipher import AES
from homeassistant import config_entries
from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr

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
    cipher = AES.new(
        normalize_beaconkey(bytes.fromhex(KEY)),
        AES.MODE_CCM,
        nonce=header + ext + mac_rev[:-1],
        mac_len=4,
    )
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


def _coord(entry):
    """The only repellent of a test entry."""
    (coordinator,) = entry.runtime_data.coordinators.values()
    return coordinator


async def _manual_entry(hass: HomeAssistant):
    hass.config.components.add("bluetooth_adapters")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "manual"}
    )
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
    low = [
        s
        for s in hass.states.async_all("binary_sensor")
        if "tablet" in s.entity_id or "pastilla" in s.entity_id
    ]
    assert low and low[0].state == "off"

    ble_callbacks[0](service_info(frame(bytes.fromhex("051002") + bytes([0, 5]))), None)
    await hass.async_block_till_done()
    assert hass.states.get(switch[0].entity_id).state == "off"
    low = [
        s
        for s in hass.states.async_all("binary_sensor")
        if s.attributes.get("device_class") == "problem"
    ]
    assert low[0].state == "on"

    # Device out of Bluetooth range and no cloud -> clear error
    with pytest.raises(HomeAssistantError, match="not in range"):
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
    coordinator = _coord(entry)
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


async def test_native_ble_power(hass: HomeAssistant, ble_callbacks) -> None:
    """Without options the Zimi command of the Mi Home plugin is used."""
    from custom_components.xiaomi_mosquito.ble import ZimiStatus

    entry = await _manual_entry(hass)
    coordinator = _coord(entry)
    assert coordinator.ble_power_configured and not coordinator.ble_custom_command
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
        patch(
            "custom_components.xiaomi_mosquito.coordinator.set_power",
            AsyncMock(return_value=ZimiStatus(power=True, tablet=37, battery=97)),
        ) as sp,
    ):
        switch = hass.states.async_all("switch")[0].entity_id
        await hass.services.async_call("switch", "turn_on", {"entity_id": switch}, blocking=True)
    assert sp.await_args.args[1] is True
    assert hass.states.get(switch).state == "on"
    assert "37" in {s.state for s in hass.states.async_all("sensor")}
    fake_client.disconnect.assert_awaited()


CREDS = {
    "user_id": "42",
    "pass_token": "PASS",
    "ssecurity": "U1NFQ1VSSVRZMTIzNDU2Nw==",
    "service_token": "TOKEN",
    "c_user_id": "",
}


def _mock_auth(verification: bool):
    from custom_components.xiaomi_mosquito.auth import XiaomiCredentials
    from custom_components.xiaomi_mosquito.exceptions import XiaomiVerificationRequired

    auth = MagicMock()
    creds = XiaomiCredentials.from_dict(CREDS)
    if verification:
        auth.login = AsyncMock(side_effect=XiaomiVerificationRequired("email", "l***@gmail.com"))
        auth.submit_verification = AsyncMock(return_value=creds)
    else:
        auth.login = AsyncMock(return_value=creds)
    return auth


def _mock_cloud():
    from custom_components.xiaomi_mosquito.auth import XiaomiCredentials

    cloud = MagicMock()
    cloud.credentials = XiaomiCredentials.from_dict(CREDS)
    cloud.get_devices = AsyncMock(
        return_value=[
            {
                "did": "blt.3.abc",
                "model": "zimi.mosq.v1",
                "mac": MAC,
                "token": TOKEN,
                "name": "Repelente",
            },
            {"did": "123", "model": "yeelink.light.x", "mac": "00:11:22:33:44:55"},
        ]
    )
    cloud.get_beaconkey = AsyncMock(return_value=KEY)
    cloud.get_props = AsyncMock(return_value={(4, 1): True, (2, 1): 80, (3, 1): 90})
    cloud.is_device_online = AsyncMock(return_value=True)
    cloud.set_prop = AsyncMock(return_value=[{"code": 0}])
    return cloud


async def test_cloud_flow_with_verification(hass: HomeAssistant, ble_callbacks) -> None:
    hass.config.components.add("bluetooth_adapters")
    auth = _mock_auth(verification=True)
    cloud = _mock_cloud()
    with (
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiAuth", return_value=auth),
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiCloud", return_value=cloud),
        patch("custom_components.xiaomi_mosquito.XiaomiCloud", return_value=cloud),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"cloud_username": "u@x.com", "cloud_password": "p", "cloud_region": "de"},
        )
        assert result["step_id"] == "verify"
        assert result["description_placeholders"]["target"] == "l***@gmail.com"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"code": "123456"}
        )
        auth.submit_verification.assert_awaited_with("123456")
        assert result["step_id"] == "select"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"devices": [MAC]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        data = result["data"]
        device = data["devices"][MAC]
        assert device["token"] == TOKEN and device["beaconkey"] == KEY
        assert device["name"] == "Repelente"
        assert data["credentials"] == CREDS
        assert "cloud_password" not in data  # the password is never stored
        await hass.async_block_till_done()

        switch = hass.states.async_all("switch")[0]
        assert switch.state == "on"
        assert switch.attributes["source"] == "cloud"
        # auto mode: BLE command not configured -> falls back to the cloud
        await hass.services.async_call(
            "switch", "turn_off", {"entity_id": switch.entity_id}, blocking=True
        )
        cloud.set_prop.assert_awaited_with("blt.3.abc", 4, 1, False)
        assert hass.states.get(switch.entity_id).state == "off"


async def test_reuse_camera_session(hass: HomeAssistant, ble_callbacks) -> None:
    """The session of Xiaomi Cloud Camera is copied: no password login at all."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    hass.config.components.add("bluetooth_adapters")
    MockConfigEntry(
        domain="xiaomi_cloud_camera",
        title="u@x.com (de)",
        data={"username": "u@x.com", "region": "de", "credentials": CREDS},
    ).add_to_hass(hass)
    cloud = _mock_cloud()
    with (
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiAuth") as auth_cls,
        patch(
            "custom_components.xiaomi_mosquito.config_flow.XiaomiCloud", return_value=cloud
        ) as cloud_cls,
        patch("custom_components.xiaomi_mosquito.XiaomiCloud", return_value=cloud),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert "reuse" in result["menu_options"]
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "reuse"}
        )
        assert result["step_id"] == "select"
        auth_cls.assert_not_called()
        assert cloud_cls.call_args.args[1].pass_token == "PASS"
        assert cloud_cls.call_args.args[2] == "de"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"devices": [MAC]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        assert result["data"]["credentials"] == CREDS
        assert result["data"]["cloud_username"] == "u@x.com"
        await hass.async_block_till_done()


async def test_no_reuse_without_camera(hass: HomeAssistant, ble_callbacks) -> None:
    hass.config.components.add("bluetooth_adapters")
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["menu_options"] == ["cloud", "manual"]


async def test_reauth(hass: HomeAssistant, ble_callbacks) -> None:
    from homeassistant.config_entries import SOURCE_REAUTH
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    hass.config.components.add("bluetooth_adapters")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=MAC,
        data={
            "mac": MAC,
            "did": "blt.3.abc",
            "token": TOKEN,
            "beaconkey": KEY,
            "cloud_username": "u@x.com",
            "cloud_region": "de",
            "credentials": {**CREDS, "service_token": "OLD"},
        },
    )
    entry.add_to_hass(hass)
    auth = _mock_auth(verification=False)
    cloud = _mock_cloud()
    with (
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiAuth", return_value=auth),
        patch("custom_components.xiaomi_mosquito.XiaomiCloud", return_value=cloud),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}, data=entry.data
        )
        assert result["step_id"] == "reauth_confirm"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"cloud_password": "p"}
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "reauth_successful"
        await hass.async_block_till_done()
    assert entry.data["credentials"]["service_token"] == "TOKEN"
    # version 1 entry (one per repellent) was migrated to the account format
    assert entry.version == 2
    assert entry.unique_id == "account_42_de"
    assert entry.data["devices"][MAC]["token"] == TOKEN
    assert "mac" not in entry.data


async def test_expired_session_starts_reauth(hass: HomeAssistant, ble_callbacks) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.xiaomi_mosquito.exceptions import XiaomiCloudAuthError

    hass.config.components.add("bluetooth_adapters")
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=MAC,
        data={
            "mac": MAC,
            "did": "blt.3.abc",
            "token": TOKEN,
            "beaconkey": KEY,
            "cloud_username": "u@x.com",
            "cloud_region": "de",
            "credentials": CREDS,
        },
    )
    entry.add_to_hass(hass)
    cloud = _mock_cloud()
    cloud.get_props = AsyncMock(side_effect=XiaomiCloudAuthError("expired"))
    with patch("custom_components.xiaomi_mosquito.XiaomiCloud", return_value=cloud):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress()
    assert any(f["context"]["source"] == "reauth" for f in flows)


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


async def test_schedule_services(hass: HomeAssistant, ble_callbacks) -> None:
    from custom_components.xiaomi_mosquito.timers import DeviceTimer

    entry = await _manual_entry(hass)
    device = next(iter(dr.async_get(hass).devices.values()))
    stored: dict[int, DeviceTimer] = {}

    async def fake_write(client, timer):
        if timer.empty:
            stored.pop(timer.slot, None)
        else:
            stored[timer.slot] = timer

    async def fake_read(client):
        return [stored.get(i, DeviceTimer(i)) for i in range(11)]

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
        patch("custom_components.xiaomi_mosquito.coordinator.sync_clock", AsyncMock()) as clock,
        patch("custom_components.xiaomi_mosquito.coordinator.write_timer", fake_write),
        patch("custom_components.xiaomi_mosquito.coordinator.read_timers", fake_read),
    ):
        result = await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"device_id": device.id, "start": "21:00", "end": "07:30", "days": ["mon", "fri"]},
            blocking=True,
            return_response=True,
        )
        assert clock.await_count >= 1  # clock set on every connection
        assert result["schedules"] == [
            {
                "slot": 0,
                "button_schedule": False,
                "enabled": True,
                "start": "21:00",
                "end": "07:30",
                "days": ["mon", "fri"],
                "repeat": "weekly",
            }
        ]
        sensor = next(
            s for s in hass.states.async_all("sensor") if s.attributes.get("schedules") is not None
        )
        assert sensor.state == "1"
        # second schedule goes to the next free slot
        result = await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"device_id": device.id, "start": "08:00", "end": "09:00", "enabled": False},
            blocking=True,
            return_response=True,
        )
        assert [s["slot"] for s in result["schedules"]] == [0, 1]
        result = await hass.services.async_call(
            DOMAIN,
            "delete_schedule",
            {"device_id": device.id, "slot": 0},
            blocking=True,
            return_response=True,
        )
        assert [s["slot"] for s in result["schedules"]] == [1]
        result = await hass.services.async_call(
            DOMAIN, "get_schedules", {"device_id": device.id}, blocking=True, return_response=True
        )
        assert result["schedules"][0]["repeat"] == "once"
    assert _coord(entry).state.schedules_read is not None


async def test_account_adds_every_repellent(hass: HomeAssistant, ble_callbacks) -> None:
    """One entry per account with all repellents; new ones are added by themselves."""
    hass.config.components.add("bluetooth_adapters")
    other_mac = "A4:C1:38:44:55:66"
    second = {
        "did": "blt.3.def",
        "model": "zimi.mosq.v1",
        "mac": other_mac,
        "token": TOKEN,
        "name": "Dormitorio",
    }
    auth = _mock_auth(verification=False)
    cloud = _mock_cloud()
    first = (await cloud.get_devices())[0]
    cloud.get_devices = AsyncMock(
        return_value=[first, second, {"did": "1", "model": "lumi.other", "mac": "x"}]
    )
    with (
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiAuth", return_value=auth),
        patch("custom_components.xiaomi_mosquito.config_flow.XiaomiCloud", return_value=cloud),
        patch("custom_components.xiaomi_mosquito.XiaomiCloud", return_value=cloud),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"cloud_username": "u@x.com", "cloud_password": "p", "cloud_region": "de"},
        )
        assert result["step_id"] == "select"
        assert result["description_placeholders"]["count"] == "2"
        # only the first one: the other is remembered as ignored
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"devices": [MAC]}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        entry = result["result"]
        assert entry.data["ignored"] == [other_mac]
        await hass.async_block_till_done()
        assert len(entry.runtime_data.coordinators) == 1

        # the user changes their mind: stop ignoring it -> added on reload
        hass.config_entries.async_update_entry(entry, data={**entry.data, "ignored": []})
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        await hass.async_block_till_done()
        assert set(entry.data["devices"]) == {MAC, other_mac}
        assert set(entry.runtime_data.coordinators) == {MAC, other_mac}
        assert entry.data["devices"][other_mac]["beaconkey"] == KEY
        assert len(hass.states.async_all("switch")) == 2

        # same account again -> already configured
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "cloud"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"cloud_username": "u@x.com", "cloud_password": "p", "cloud_region": "de"},
        )
        assert result["type"] is FlowResultType.ABORT
        assert result["reason"] == "already_configured"


async def test_schedules_follow_daylight_saving(hass: HomeAssistant, ble_callbacks) -> None:
    """After a DST change the schedules are written again with the same local times."""
    from custom_components.xiaomi_mosquito.coordinator import WX08ZMCoordinator
    from custom_components.xiaomi_mosquito.timers import DeviceTimer

    entry = await _manual_entry(hass)
    device = next(iter(dr.async_get(hass).devices.values()))
    coordinator = _coord(entry)
    stored: dict[int, DeviceTimer] = {}

    async def fake_write(client, timer):
        if timer.empty:
            stored.pop(timer.slot, None)
        else:
            stored[timer.slot] = timer

    async def fake_read(client):
        return [stored.get(i, DeviceTimer(i)) for i in range(11)]

    offset = {"value": 60}  # winter, UTC+1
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
        patch("custom_components.xiaomi_mosquito.coordinator.sync_clock", AsyncMock()),
        patch("custom_components.xiaomi_mosquito.coordinator.write_timer", fake_write),
        patch("custom_components.xiaomi_mosquito.coordinator.read_timers", fake_read),
        patch.object(WX08ZMCoordinator, "_utc_offset", staticmethod(lambda: offset["value"])),
    ):
        await hass.services.async_call(
            DOMAIN,
            "set_schedule",
            {"device_id": device.id, "slot": 0, "start": "21:00", "end": "07:00"},
            blocking=True,
            return_response=True,
        )
        assert (stored[0].start_h, stored[0].end_h) == (20, 6)
        assert entry.data["devices"][MAC]["schedule_utc_offset"] == 60
        assert not coordinator.dst_adjust_pending

        offset["value"] = 120  # summer time starts
        assert coordinator.dst_adjust_pending
        await coordinator._async_check_dst()
        assert (stored[0].start_h, stored[0].end_h) == (19, 5)
        assert entry.data["devices"][MAC]["schedule_utc_offset"] == 120
        assert coordinator.state.schedules[0]["start"] == "21:00"
        assert not coordinator.dst_adjust_pending

        # with the option off nothing is rewritten (like Mi Home: they move one hour)
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, "adjust_schedules_dst": False}
        )
        await hass.async_block_till_done()
        coordinator = _coord(entry)
        offset["value"] = 60
        assert not coordinator.dst_adjust_pending
        result = await hass.services.async_call(
            DOMAIN, "get_schedules", {"device_id": device.id}, blocking=True, return_response=True
        )
        assert (stored[0].start_h, stored[0].end_h) == (19, 5)
        assert result["schedules"][0]["start"] == "20:00"
