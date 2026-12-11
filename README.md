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
| Turn on/off over Bluetooth | GATT write after login | ⚠️ see below |
| Turn on/off via cloud/hub | `miotspec/prop/set` (Xiaomi forwards it to the hub) | ⚠️ see below |

### Real limitations (important)

* **Cloud / hub:** in the official MIoT spec of `zimi.mosq.v1` the `on`
  property (siid 4, piid 1) is **read/notify only**, and the product config in
  Mi Home has `bt_gateway: 0`. Xiaomi therefore does **not** allow switching it
  through a hub. The integration still tries (modes `auto`/`cloud`) and shows
  Xiaomi's exact error if it is rejected. What the hub does provide is the
  **state**, which the integration reads when Bluetooth is silent.
* **Bluetooth:** authentication (token login) is implemented and tested
  against the APK logic. The **exact** on/off command is not in the APK: it
  lives in the device's React‑Native plugin, which Mi Home downloads from Xiaomi
  the first time you open the device. That is why the command is
  **configurable in Options**, and the integration ships tools to obtain it
  automatically from your account (see "Bluetooth control").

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
   (Europe = `de`). BLE token, beacon key and `did` are fetched automatically.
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

## Bluetooth control: getting the command

Everything can be done from Home Assistant (Developer tools → Actions):

1. `xiaomi_mosquito.fetch_plugin` → downloads the official `zimi.mosq.v1` plugin
   from your account into `/config/xiaomi_mosquito/plugin/`.
2. `xiaomi_mosquito.ble_discover` → connects (adapter or proxy), logs in with the
   token and returns the full GATT table.
3. With that, the characteristic and on/off bytes are identified
   (`tools/analyze_plugin.py /config/xiaomi_mosquito/plugin` searches for them).
   Test them with `xiaomi_mosquito.ble_write` and save them in *Options*. Please
   share the output (open an issue) so the command can be built in for everyone.

From a PC you can also use:

```bash
pip install aiohttp cryptography bleak
python3 tools/xiaomi_cloud.py --region de --plugin
python3 tools/analyze_plugin.py wx08zm_plugin
python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <token> --dump
```

## Actions (services)

| Action | Description |
| --- | --- |
| `xiaomi_mosquito.ble_discover` | BLE login + GATT dump (returns a response) |
| `xiaomi_mosquito.ble_write` | Raw write to a characteristic (hex, optionally encrypted) |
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
