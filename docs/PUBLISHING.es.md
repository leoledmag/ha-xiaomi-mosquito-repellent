# Publicar en HACS / el Marketplace de Home Assistant

[English](PUBLISHING.md) | **Español**

Desde Home Assistant 2026.11, HACS viene integrado en Home Assistant como
**Marketplace**: estar en la tienda por defecto de HACS es lo que hace que la
integración aparezca ahí. Requisitos revisados el 2026-12-11
(<https://hacs.xyz/docs/publish/include>, <https://hacs.xyz/docs/publish/integration>).

## Estado de este repositorio

| Requisito | Estado |
| --- | --- |
| Repo público en GitHub, issues activadas | ⬜ revisar en *Settings* |
| Descripción | ⬜ poner en *About* |
| Topics | ⬜ poner en *About* (sin ellos falla la acción de HACS) |
| Licencia OSI que GitHub reconozca | ✅ MIT (`LICENSE`) |
| `hacs.json` con `name` | ✅ |
| Una sola integración en `custom_components/xiaomi_mosquito/` | ✅ |
| `manifest.json` con `domain`, `documentation`, `issue_tracker`, `codeowners`, `name`, `version` | ✅ |
| Imágenes en `custom_components/xiaomi_mosquito/brand/` (`icon.png` obligatorio) | ✅ icono, logo y variantes oscuras |
| Sin imágenes de la marca Home Assistant ni dominio de core | ✅ |
| La acción de HACS pasa sin ignorar nada | ⬜ pasa al poner los topics |
| Hassfest pasa | ✅ |
| Al menos una release completa de GitHub (no solo etiqueta) | ⬜ lanzar el flujo *Release* |

Topics sugeridos: `home-assistant hacs xiaomi mijia bluetooth ble esphome
mosquito-repellent miot custom-integration`.

## Pasos

1. Completa los ⬜ de arriba y espera a que **Validate** (HACS + Hassfest) y
   **Lint and tests** estén en verde en `main`.
2. Publica la primera versión: **Actions → Release → Run workflow** (versión de
   `manifest.json`, notas de `CHANGELOG.md`).
3. Haz un fork de <https://github.com/hacs/default> desde tu cuenta personal (la
   PR debe ser editable, no desde una organización) y crea una rama desde `master`.
4. Añade `leoledmag/ha-xiaomi-mosquito-repellent` al fichero `integration` **en
   orden alfabético**.
5. Abre la PR y rellena la plantilla entera. Todas las comprobaciones
   automáticas deben pasar (brands, conflicto con core, manifest,
   hacs-validation, manifest de HACS, archivado, releases, propietario,
   licencia, repositorio, lint).
6. Espera la revisión (puede tardar meses). Si la pasan a borrador, corrige y
   márcala *ready for review*. Tras fusionarla, el repo aparece en el siguiente
   escaneo programado.

Mientras tanto se puede añadir como **repositorio personalizado** en HACS.

## Núcleo de Home Assistant

Entrar en el núcleo de Home Assistant es otro proceso (revisión de código en
`home-assistant/core`, una librería en PyPI, la escala de calidad de
integraciones e imágenes en `home-assistant/brands` en lugar de `brand/`). No
está previsto mientras no se confirme el comando Bluetooth de encendido.
