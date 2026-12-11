# Changelog

**English** | Spanish notes are included in each release when relevant.

Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Versions follow Home Assistant's scheme: **year.month.number** (`2026.12.0`,
`2026.12.1`, `2027.1.0`…). Beta versions add `b0`, `b1`… (`2027.1.0b0`).

## [Unreleased]

### Fixed
- Read switch state and tablet level from the cloud while Bluetooth has not
  reported them yet (the device only advertises them when they change).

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

[Unreleased]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.1...HEAD
[2026.12.1]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/compare/2026.12.0...2026.12.1
[2026.12.0]: https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/releases/tag/2026.12.0
