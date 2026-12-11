# WX08ZM protocol (`zimi.mosq.v1`)

**English** | [Español](PROTOCOL.es.md)

Source: Mi Home `com.xiaomi.smarthome` 11.10.701 (APK), classes decompiled
with jadx, plus the public MIoT specification.

## Product (assets/device_config/plugin_config_cn-zh_cn)

```
model zimi.mosq.v1, pd_id 1034 (0x040A), pid 6 (BLE)
bt_is_secure 0  -> "legacy" authentication (no security chip)
bt_bind_style 2, bt_match 1, bt_gateway 0 (no control through a gateway)
```

## MIoT specification

`urn:miot-spec-v2:device:mosquito-dispeller:0000A065:zimi-v1:1`

| siid | piid | property | format | access |
| --- | --- | --- | --- | --- |
| 2 | 1 | repellent-left-level | uint8 % | read, notify |
| 3 | 1 | battery-level | uint8 % | read, notify |
| 4 | 1 | on | bool | read, notify |

## MiBeacon

Service 0xFE95, encrypted MiBeacon v2/v3 (AES‑CCM, 12 byte key expanded to 16
by inserting `8d3d3c97` at position 6).

* nonce = `frctrl(2) + pid(2) + frame_cnt(1) + ext_cnt(3) + reversed_mac[0:5]`
* object `0x1005`: `[on/off, tablet %]`
* object `0x100A`: `[battery %]`

## Legacy BLE login (`_m_j.rh2`)

Characteristic = `0000xxxx-0000-1000-8000-00805f9b34fb` inside service FE95.

1. enable notify on `0x0001`
2. write `00 bc 43 cd` (int `0xCD43BC00` LE) to `0x0010`
3. device notifies `n` → `c = RC4(token, n)`; `session = token` with
   `session[0..3] ^= c[0..3]`
4. write `RC4(session, 09 ac bf 93)` to `0x0001`
5. device notifies `m`; OK when `RC4(session, m)[0:4] == c9 58 9a 36`

`RC4` = `BLECipher.nativeEncrypt` from `libblecipher.so` (verified by
emulating the ARM64 binary: standard RC4, no drop).

The token is `Device.getToken()` from the cloud device list
(`/home/device_list`), copied by Mi Home into its BLE cache
(`bluetooth.model.OooO00o.o00000oO`).

The **registration** flow (`_m_j.zi2`, `0xDE85CA90`, mixA/mixB) creates a new
token and is never used.

## Zimi service (Mi Home plugin)

From the React-Native plugin of `zimi.mosq.v1` (plugin 1000054, version 155,
`main.bundle`). Service `0000fe01-0000-1000-8000-00805f9b34fb`; the
characteristics reuse the 16 bit ids of the Xiaomi service, so `0x0001` exists
twice and must be looked up per service. The plugin connects with the legacy
login above and then reads/writes **plain** bytes:

| Char | Content | Access |
| --- | --- | --- |
| `0x0001` | `[status, delay_lo, delay_hi]`; status 0 = off, 1 = on (3 also shown as on) | read, write, notify |
| `0x0002` | `[battery %, tablet %, motor]` | read, notify |
| `0x0003`/`0x0004`/`0x0006` | timers (id, content, valid indexes) | |
| `0x0005` | Unix time, 4 bytes LE | write |

On/off (`onOpen2Close`): write `[1 or 0] + delay (LE16)` to `0x0001`, keeping the
delay read from the device. OTA uses service `00010203-0405-0607-0809-0a0b0c0d1912`.

## Cloud

* `/home/device_list` → `did`, `mac`, `token`
* `/v2/device/blt_get_beaconkey {"did","pdid":1}` → `beaconkey`
* `/miotspec/prop/get` → state; `/miotspec/prop/set` of `on` is rejected with `-704030023`
* `/v2/plugin/fetch_plugin` → device RN plugin (contains the GATT on/off command)
