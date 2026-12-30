<p align="center">
  <img src="assets/logo.png" alt="Xiaomi Mosquito Repellent (unofficial)" width="480">
</p>

# Xiaomi Mosquito Repellent for Home Assistant (unofficial)

**English** | [Español](README.es.md)

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=leoledmag&repository=ha-xiaomi-mosquito-repellent&category=integration)
[![Validate](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/validate.yml/badge.svg)](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/validate.yml)
[![Lint and tests](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/tests.yml/badge.svg)](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/tests.yml)

> **Unofficial project.** Not affiliated with, authorised or endorsed by Xiaomi.
> "Xiaomi", "Mijia" and "Mi Home" are trademarks of their owners.

Custom integration (HACS) for the **Mijia Mosquito Repellent Smart Version
WX08ZM** (`zimi.mosq.v1`, "米家驱蚊器智能版").

It is based on how the **Mi Home 11.10.701** app works: the Bluetooth login
protocol, the encryption and the cloud endpoints come from analysing the APK
(see [docs/PROTOCOL.md](docs/PROTOCOL.md)).

## Features

| Feature | How | Status |
| --- | --- | --- |
| On/off state | Encrypted MiBeacon BLE advertisements (passive, no connection) | ✅ |
| Tablet remaining (%) | BLE advertisements (object 0x1005) | ✅ |
| Battery | BLE advertisements (object 0x100A) | ✅ |
| "Replace tablet" alert | Configurable threshold | ✅ |
| Works with the host Bluetooth **and ESPHome Bluetooth proxies** | HA Bluetooth API | ✅ |
| Automatic keys (BLE token + beacon key) | Xiaomi account login | ✅ |
| State from the Xiaomi cloud / hub when BLE is out of range | `miotspec/prop/get` | ✅ |
| Bluetooth login with the token (like Mi Home) | Mi BLE *legacy auth* (RC4) | ✅ |
| Turn on/off over Bluetooth | Zimi service `0xFE01`, characteristic `0x0001` (from the Mi Home plugin) | ✅ |
| Read state over Bluetooth on demand | Characteristics `0x0001` and `0x0002` | ✅ |
| Schedules stored in the device (work without Home Assistant) | Characteristics `0x0003`–`0x0006` | ✅ |
| Turn on/off via cloud/hub | `miotspec/prop/set` | ❌ Xiaomi rejects it (see below) |

### Real limitations (important)

* **Cloud / hub:** in the official MIoT spec of `zimi.mosq.v1` the `on`
  property (siid 4, piid 1) is **read/notify only**, and the product config in
  Mi Home has `bt_gateway: 0`. Xiaomi rejects the command (error
  `-704030023`), so **switching it on/off needs Bluetooth** (host adapter or an
  ESPHome proxy within range). The cloud/hub still provides the **state** when
  Bluetooth is silent.
* **Bluetooth:** the device advertises the switch state and tablet level only
  when they change. When they are unknown the integration asks the cloud, and
  the *Read by Bluetooth* button reads them directly.

## Installation

### HACS
1. HACS → Integrations → ⋮ → *Custom repositories*.
2. Add this repository URL as an **Integration**.
3. Install *Xiaomi Mosquito Repellent (unofficial)* and restart Home Assistant.

Or use the **Open in HACS** button above. Since Home Assistant 2026.11 HACS is the built-in *Marketplace*; the default-store submission is described in [docs/PUBLISHING.md](docs/PUBLISHING.md).

### Manual
Copy `custom_components/xiaomi_mosquito` to `/config/custom_components/` and restart.

## Configuration

Requirements: the HA **Bluetooth** integration (local adapter or an
[ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html)
with `active: true` so it can connect).

The device shows up under *Discovered*. Otherwise:
*Settings → Devices & services → Add integration → Xiaomi Mosquito Repellent*.

1. **Xiaomi account (recommended)**: username, password and server
   (Europe = `de`). **All the compatible repellents of the account** are
   listed (all selected) and added in a single entry, with their BLE token,
   beacon key and `did`. Repellents bound to the account later are added
   automatically (option *Add new repellents of the account automatically*);
   a repellent deleted from Home Assistant is not added again.
   - If Xiaomi asks for **two-step verification**, it sends a code by SMS or
     email and Home Assistant asks for it directly. If it asks for a
     **captcha**, the image is shown in the form.
   - The **password is never stored**: only the session (`passToken`) is kept
     and renewed automatically. If it ever expires, Home Assistant shows a
     *Re-authenticate* notice and only asks for the password again.
2. **Reuse the Xiaomi Cloud Camera session** (only shown if
   [ha-xiaomi-cloud-camera](https://github.com/leoledmag/ha-xiaomi-cloud-camera)
   is set up): copies its Xiaomi session, so there is no password and no new
   login. Useful when Xiaomi temporarily blocks new logins after too many
   attempts. The copy is independent: each integration renews its own session.
   It is also offered when re-authenticating.
3. **Manual**: MAC, token (24 hex) and beacon key (24 hex). You can get them
   with `tools/xiaomi_cloud.py` or Xiaomi‑cloud‑tokens‑extractor.

> ⚠️ The device must stay bound in Mi Home: token and beacon key belong to
> that binding. The integration **never** runs the BLE "registration" (which
> would unbind the device).

### Options
* **Control mode**: `auto` (Bluetooth, then cloud/hub on failure), `ble`, `cloud`.
* **Cloud polling** (min): only used while no BLE advertisements arrive.
* **Minutes without advertisements** before Bluetooth is considered lost.
* **Low tablet threshold**.
* **Bluetooth power command**: characteristic UUID + hex payloads for on/off +
  whether they are encrypted with the session (RC4 with the token, like Mi
  Home's `encryptMessage`).

## Entities

* `switch.<name>` – power (attributes: source, last BLE/cloud update, last error).
* `sensor` – tablet remaining (%), battery (%), RSSI, data source, last update.
* `binary_sensor` – replace tablet, Bluetooth reachable.
* `button` – refresh from cloud, GATT discovery (disabled by default).

## Bluetooth control

The on/off command comes from the official Mi Home plugin of `zimi.mosq.v1`
(plugin 1000054, version 155) and is built in: nothing has to be configured.
Home Assistant connects (adapter or ESPHome proxy, which must support active
connections), logs in with the BLE token like Mi Home, writes the command and
reads the new state back. Details in [docs/PROTOCOL.md](docs/PROTOCOL.md).

The *Options* still allow a custom characteristic and payloads, for other
firmware versions; leave them empty to use the built-in command.

Tools to inspect a device:

```bash
pip install aiohttp cryptography bleak
python3 tools/xiaomi_cloud.py --region de --plugin
python3 tools/analyze_plugin.py wx08zm_plugin
python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <token> --dump
```

## Schedules

The repellent stores up to **10 schedules** (turn on at a time, off at another,
once or on chosen weekdays) plus the **button schedule** (slot 10, the 10 hour
daily cycle of the Mi Home app). They run on the device itself, so they work
even when Home Assistant or Bluetooth are down. The device clock is set on
every Bluetooth connection, like Mi Home does.

* `xiaomi_mosquito.set_schedule`: `start`, `end` (local time), `days`
  (`mon`…`sun`, empty = once), `enabled`, optional `slot` (first free one if
  omitted). Returns the stored list.
* `xiaomi_mosquito.get_schedules` / *Read schedules* button: reads them.
* `xiaomi_mosquito.delete_schedule`: deletes a slot.
* The *Schedules* sensor shows the number of active schedules and the list in
  its attributes (`minutes_to_next_change` too).

```yaml
action: xiaomi_mosquito.set_schedule
data:
  device_id: <your device>
  start: "21:00"
  end: "07:00"
  days: [mon, tue, wed, thu, fri, sat, sun]
```

Times are saved in UTC like the Mi Home plugin does. **Daylight saving time is
handled automatically**: Home Assistant remembers the UTC offset the schedules
were written with, checks it every hour and, when it changes, writes them again
over Bluetooth with the same local times (retrying every hour while the device
is out of range). It can be turned off in *Options* (*Adjust schedules for
daylight saving time*); then they move one hour, as in Mi Home.

## Actions (services)

| Action | Description |
| --- | --- |
| `xiaomi_mosquito.get_schedules` / `set_schedule` / `delete_schedule` | Schedules stored in the device (return the list) |
| `xiaomi_mosquito.ble_read` | Read power, tablet and battery over Bluetooth (returns a response) |
| `xiaomi_mosquito.ble_discover` | BLE login + GATT dump (returns a response) |
| `xiaomi_mosquito.ble_write` | Raw write to a characteristic (hex, optionally encrypted; `service` for repeated UUIDs) |
| `xiaomi_mosquito.fetch_plugin` | Download the official Mi Home plugin |
| `xiaomi_mosquito.cloud_refresh` | Read the state stored in the cloud |

## Notes
* HA's built-in `xiaomi_ble` integration also detects this model (with the
  tablet level mislabelled as "temperature"). If you use this integration,
  ignore/remove that device in `xiaomi_ble` to avoid duplicates.
* ESPHome proxies need active connections (`bluetooth_proxy: active: true`)
  for control/discovery.

## Development

```bash
pip install -r requirements_test.txt
pytest -q    # protocol + integration inside Home Assistant
```

## Credits

* Xiaomi account login (captcha, two-step verification, `passToken` renewal)
  taken from [ha-xiaomi-cloud-camera](https://github.com/leoledmag/ha-xiaomi-cloud-camera),
  itself based on [go2rtc](https://github.com/AlexxIT/go2rtc) (MIT, Alexey Khit)
  and [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor)
  (MIT, Piotr Machowski).

Versions follow Home Assistant (**year.month.number**, e.g. `2026.12.0`); see [CHANGELOG.md](CHANGELOG.md) and [CONTRIBUTING.md](CONTRIBUTING.md).

MIT license. Not affiliated with Xiaomi.
