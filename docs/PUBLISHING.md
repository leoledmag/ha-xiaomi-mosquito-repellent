# Publishing to HACS / the Home Assistant Marketplace

**English** | [Español](PUBLISHING.es.md)

Since Home Assistant 2026.11, HACS is built into Home Assistant as the
**Marketplace**: being listed in the HACS default store is what makes the
integration appear there. Requirements checked on 2026-12-11
(<https://hacs.xyz/docs/publish/include>, <https://hacs.xyz/docs/publish/integration>).

## Status of this repository

| Requirement | Status |
| --- | --- |
| Public GitHub repository, issues enabled | ⬜ check in *Settings* |
| Description | ⬜ set in *About* |
| Topics | ⬜ set in *About* (HACS action fails without them) |
| OSI licence GitHub can identify | ✅ MIT (`LICENSE`) |
| `hacs.json` with `name` | ✅ |
| One integration in `custom_components/xiaomi_mosquito/` | ✅ |
| `manifest.json` with `domain`, `documentation`, `issue_tracker`, `codeowners`, `name`, `version` | ✅ |
| Brand images in `custom_components/xiaomi_mosquito/brand/` (`icon.png` required) | ✅ icon, logo and dark variants |
| No Home Assistant branded images, no core domain override | ✅ |
| HACS action passes with no ignores | ⬜ passes once topics are set |
| Hassfest passes | ✅ |
| At least one full GitHub release (not only a tag) | ⬜ run the *Release* workflow |

Suggested topics: `home-assistant hacs xiaomi mijia bluetooth ble esphome
mosquito-repellent miot custom-integration`.

## Steps

1. Complete the ⬜ items above and wait for **Validate** (HACS + Hassfest) and
   **Lint and tests** to be green on `main`.
2. Publish the first release: **Actions → Release → Run workflow** (version
   from `manifest.json`, notes from `CHANGELOG.md`).
3. Fork <https://github.com/hacs/default> from a personal account (the PR must
   be editable, not from an organization), create a branch from `master`.
4. Add `leoledmag/ha-xiaomi-mosquito-repellent` to the `integration` file **in
   alphabetical order**.
5. Open the PR and fill the template completely. All automated checks must
   pass (brands, core domain conflict, manifest, hacs-validation, HACS manifest,
   archived, releases, owner, license, repository, lint).
6. Wait for review (it can take months). If the PR is set to draft, fix the
   comments and mark it *ready for review*. After merge the repository appears
   in the next scheduled scan.

Until then users can add it as a **custom repository** in HACS.

## Home Assistant core

Moving into Home Assistant core is a different process (code review in
`home-assistant/core`, a library on PyPI, the integration quality scale, and
brand images in `home-assistant/brands` instead of `brand/`). It is not planned
while the Bluetooth power command is not confirmed.
