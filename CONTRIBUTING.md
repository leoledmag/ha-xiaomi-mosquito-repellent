# Contributing

**English** | [Español](CONTRIBUTING.es.md)

Thanks for helping! This is an **unofficial** project, not affiliated with Xiaomi.

## Development

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q
```

`tests/` covers the protocol (crypto, MiBeacon, BLE login, cloud) without Home
Assistant; `tests_ha/` runs the integration inside a real Home Assistant core.
CI also installs the Bluetooth requirements of Home Assistant (see
`.github/workflows/tests.yml`).

## Rules

- Never log or commit passwords, tokens, beacon keys or personal data.
- If something can not be done, say so clearly: do not leave code that only
  pretends to work.
- User-facing texts go in `strings.json` and `translations/` (English and Spanish).
- Documentation is in English (`*.md`) with a Spanish copy (`*.es.md`).
- Update `CHANGELOG.md` for user-visible changes.

## Supporting the Bluetooth power command

If you own the device, run the `xiaomi_mosquito.fetch_plugin` and
`xiaomi_mosquito.ble_discover` actions (or `tools/`) and open an issue with the
output (remove tokens and keys first).

## Releasing (maintainers)

Versions follow Home Assistant: **year.month.number**. The first release of a
month is `YYYY.M.0` and each new one in the same month adds 1 (`2026.12.0`,
`2026.12.1`, then `2027.1.0`). Betas add `b0`, `b1`… and are published as
pre-releases.

1. Update `version` in `custom_components/xiaomi_mosquito/manifest.json` and
   `CHANGELOG.md`.
2. Merge into `main` and run **Actions → Release → Run workflow** (or push a tag
   with the version, e.g. `2026.12.0`, without `v`). The workflow creates the tag
   and the GitHub release with the integration zip.
