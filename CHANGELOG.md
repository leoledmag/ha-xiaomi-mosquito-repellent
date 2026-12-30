# Changelog

**English** | Spanish notes are included in each release when relevant.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Versions follow Home Assistant's scheme: **year.month.number** (`2026.12.0`,
`2026.12.1`, `2027.1.0`…). Beta versions add `b0`, `b1`… (`2027.1.0b0`).

## [Unreleased]

## [2026.12.6] - 2026-12-30

### Added
- Integration category (`appliances_cleaning`) in the manifest.

## [2026.12.5] - 2026-12-30

### Added
- Schedules follow daylight saving time: the UTC offset they were written with
  is remembered and, when it changes, they are written again with the same
  local times (checked every hour, retried while the device is out of range).
  New option *Adjust schedules for daylight saving time*, on by default.

## [2026.12.4] - 2026-12-11

### Changed
- One entry per Xiaomi account with **all** its compatible repellents (all
  selected in the setup) instead of one entry per device. Repellents bound to
  the account later are added automatically (new option, on by default); a
  repellent deleted in Home Assistant is not added again.
- Existing entries are migrated automatically (entities and history are kept).

## [2026.12.3] - 2026-12-11

### Added
- Schedules stored in the repellent (from the Mi Home plugin): up to 10
  on/off schedules plus the button schedule, which run on the device even
  without Home Assistant. Actions `set_schedule`, `get_schedules` and
  `delete_schedule`, a *Read schedules* button and a *Schedules* sensor.
- The device clock is set on every Bluetooth connection, like Mi Home.
- Switch attributes `device_power_status` and `minutes_to_next_change`.

## [2026.12.2] - 2026-12-11

### Added
- Built-in Bluetooth on/off command, taken from the official Mi Home plugin of
  `zimi.mosq.v1`: Zimi service `0xFE01`, characteristic `0x0001`. Nothing to
  configure; the state is read back after each command.
- *Read by Bluetooth* button and `xiaomi_mosquito.ble_read` action (power,
  tablet and battery).
- `service` field in `xiaomi_mosquito.ble_write` for repeated UUIDs.

### Fixed
- Bluetooth login and `ble_discover` failed with "Multiple Characteristics with
  this UUID": characteristics are now looked up inside their service.
- Read switch state and tablet level from the cloud while Bluetooth has not
  reported them yet (the device only advertises them when they change).
- Deprecated `DeviceEntry.config_entries` access in the actions.

## [2026.12.1] - 2026-12-11

### Added
- Set up (and re-authenticate) by reusing the Xiaomi session of the Xiaomi
  Cloud Camera integration: no password and no new login, useful while Xiaomi
  blocks new logins after too many attempts.

## [2026.12.0] - 2026-12-11

### Added
- First release for the Xiaomi Mijia Mosquito Repellent Smart Version WX08ZM
  (`zimi.mosq.v1`).
- Power state, tablet remaining and battery from encrypted MiBeacon
  advertisements, through the host Bluetooth adapter or ESPHome Bluetooth proxies.
- Xiaomi account login with two-step verification (SMS/email code) and captcha
  inside Home Assistant; the password is never stored and the session renews
  itself with `passToken`, with a re-authentication flow if it expires.
- Automatic BLE token and beacon key from the Xiaomi cloud, or manual entry.
- Mi BLE legacy login (from the Mi Home 11.10.701 app) and a configurable
  Bluetooth power command, plus Xiaomi cloud/hub fallback.
- Actions to discover the GATT table, write raw Bluetooth data, download the
  official Mi Home plugin and refresh from the cloud.
- "Replace tablet" alert, Bluetooth reachability and diagnostics.
- English and Spanish interface and documentation.
- Unofficial logo in the Xiaomi Home colours (`brand/` folder, Home Assistant 2026.3+).

[Unreleased]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.6...HEAD
[2026.12.6]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.5...2026.12.6
[2026.12.5]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.4...2026.12.5
[2026.12.4]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.3...2026.12.4
[2026.12.3]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.2...2026.12.3
[2026.12.2]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.1...2026.12.2
[2026.12.1]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.0...2026.12.1
[2026.12.0]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/releases/tag/2026.12.0
