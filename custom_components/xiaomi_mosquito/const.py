"""Constants for the Xiaomi Mosquito Repellent integration."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "xiaomi_mosquito"
MANUFACTURER: Final = "Xiaomi"
MODEL_NAME: Final = "Mosquito Repellent Smart Version (WX08ZM)"

# Mi Home model and MiBeacon product id (pd_id 1034 in Mi Home's device config)
MODEL: Final = "zimi.mosq.v1"
SUPPORTED_MODELS: Final = ("zimi.mosq.v1",)
PRODUCT_ID: Final = 0x040A

# Xiaomi BLE service / characteristics (com.xiaomi.smarthome ... zm2 in the APK)
SERVICE_FE95: Final = "0000fe95-0000-1000-8000-00805f9b34fb"


def ble_uuid16(value: int) -> str:
    """Return a full 128 bit UUID for a 16 bit Bluetooth SIG id."""
    return f"0000{value:04x}-0000-1000-8000-00805f9b34fb"


CHAR_AUTH: Final = ble_uuid16(0x0001)  # token exchange (write + notify)
CHAR_FIRMWARE: Final = ble_uuid16(0x0004)  # firmware version (read)
CHAR_AUTH_INIT: Final = ble_uuid16(0x0010)  # auth control point (write)

# Zimi service with the device functions, taken from the Mi Home plugin of
# zimi.mosq.v1 (plugin 1000054, version 155). Its characteristics reuse the
# 16 bit ids 0x0001... so they must always be looked up inside this service.
SERVICE_ZIMI: Final = ble_uuid16(0xFE01)
CHAR_ZIMI_POWER: Final = ble_uuid16(0x0001)  # [status, delay LE16] read/write/notify
CHAR_ZIMI_LEFT: Final = ble_uuid16(0x0002)  # [battery %, tablet %, motor] read/notify
CHAR_ZIMI_TIMER_ID: Final = ble_uuid16(0x0003)  # select a schedule slot (write)
CHAR_ZIMI_TIMER: Final = ble_uuid16(0x0004)  # content of the selected slot
CHAR_ZIMI_CLOCK: Final = ble_uuid16(0x0005)  # Unix time, 4 bytes LE (write)
CHAR_ZIMI_TIMER_INDEX: Final = ble_uuid16(0x0006)  # 11 bytes, 0xFF = empty slot
# power status byte: 0 = off, 1 = on; the plugin also treats 3 as on
POWER_ON_VALUES: Final = (1, 3)

# Legacy ("bt_is_secure": 0) Mi BLE login, taken from the Mi Home 11.10.701 APK
# (class _m_j.rh2). Integers are written little endian.
LEGACY_LOGIN_START: Final = 0xCD43BC00
LEGACY_LOGIN_CONFIRM: Final = 0x93BFAC09
LEGACY_LOGIN_EXPECTED: Final = 0x369A58C9
# Registration (class _m_j.zi2). Never used: it would replace the token and
# unbind the device from the Mi Home account.
LEGACY_REGISTER_START: Final = 0xDE85CA90

# MIoT spec: urn:miot-spec-v2:device:mosquito-dispeller:0000A065:zimi-v1:1
SPEC_TABLET: Final = (2, 1)  # repellent-left-level, %, read/notify
SPEC_BATTERY: Final = (3, 1)  # battery-level, %, read/notify
SPEC_POWER: Final = (4, 1)  # mosquito-dispeller.on, bool, read/notify

# MiBeacon objects broadcast by the device
OBJ_POWER_TABLET: Final = 0x1005  # [switch, consumable %]
OBJ_BATTERY: Final = 0x100A  # [battery %]

# Config entry keys
CONF_MAC: Final = "mac"
CONF_DID: Final = "did"
CONF_TOKEN: Final = "token"
CONF_BEACONKEY: Final = "beaconkey"
CONF_CLOUD_USERNAME: Final = "cloud_username"
CONF_CLOUD_PASSWORD: Final = "cloud_password"  # only used in the login form, never stored
CONF_CLOUD_REGION: Final = "cloud_region"
CONF_CREDENTIALS: Final = "credentials"  # userId/passToken/ssecurity/serviceToken
CONF_DEVICES: Final = "devices"  # {mac: {did, token, beaconkey, name}}
CONF_NAME: Final = "name"
CONF_SCHEDULE_OFFSET: Final = "schedule_utc_offset"  # minutes, when schedules were saved
CONF_IGNORED: Final = "ignored"  # MACs removed by the user (not added again)

# Options
OPT_CONTROL_MODE: Final = "control_mode"
OPT_CLOUD_POLL: Final = "cloud_poll_minutes"
OPT_BLE_STALE: Final = "ble_stale_minutes"
OPT_BLE_POWER_CHAR: Final = "ble_power_characteristic"
OPT_BLE_POWER_ON: Final = "ble_power_on_payload"
OPT_BLE_POWER_OFF: Final = "ble_power_off_payload"
OPT_BLE_ENCRYPT: Final = "ble_encrypt_payload"
OPT_TABLET_LOW: Final = "tablet_low_threshold"
OPT_AUTO_ADD: Final = "auto_add_devices"
OPT_DST_ADJUST: Final = "adjust_schedules_dst"

CONTROL_AUTO: Final = "auto"
CONTROL_BLE: Final = "ble"
CONTROL_CLOUD: Final = "cloud"
CONTROL_MODES: Final = (CONTROL_AUTO, CONTROL_BLE, CONTROL_CLOUD)

DEFAULT_CLOUD_POLL: Final = 5
DEFAULT_BLE_STALE: Final = 15
DEFAULT_TABLET_LOW: Final = 10

CLOUD_REGIONS: Final = ("cn", "de", "us", "ru", "sg", "i2")

SOURCE_BLE: Final = "bluetooth"
SOURCE_CLOUD: Final = "cloud"
SOURCE_COMMAND: Final = "command"

SERVICE_BLE_DISCOVER: Final = "ble_discover"
SERVICE_BLE_WRITE: Final = "ble_write"
SERVICE_FETCH_PLUGIN: Final = "fetch_plugin"
SERVICE_CLOUD_REFRESH: Final = "cloud_refresh"
SERVICE_BLE_READ: Final = "ble_read"
SERVICE_GET_SCHEDULES: Final = "get_schedules"
SERVICE_SET_SCHEDULE: Final = "set_schedule"
SERVICE_DELETE_SCHEDULE: Final = "delete_schedule"
