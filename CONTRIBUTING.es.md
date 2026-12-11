# Contribuir

[English](CONTRIBUTING.md) | **Español**

¡Gracias por ayudar! Es un proyecto **no oficial**, sin relación con Xiaomi.

## Desarrollo

```bash
pip install -r requirements_test.txt
ruff check . && ruff format --check .
pytest -q
```

`tests/` cubre el protocolo (cifrado, MiBeacon, login BLE, nube) sin Home
Assistant; `tests_ha/` ejecuta la integración dentro de un núcleo real de Home
Assistant. CI instala además los requisitos Bluetooth de Home Assistant (ver
`.github/workflows/tests.yml`).

## Normas

- Nunca registres ni subas contraseñas, tokens, beacon keys ni datos personales.
- Si algo no se puede hacer, dilo claramente: no dejes código que aparente funcionar.
- Los textos de la interfaz van en `strings.json` y `translations/` (inglés y español).
- La documentación va en inglés (`*.md`) con copia en español (`*.es.md`).
- Actualiza `CHANGELOG.md` si el cambio afecta a los usuarios.

## Comando Bluetooth de encendido

Si tienes el dispositivo, ejecuta las acciones `xiaomi_mosquito.fetch_plugin` y
`xiaomi_mosquito.ble_discover` (o las de `tools/`) y abre una issue con la salida
(quitando antes tokens y claves).

## Publicar una versión (mantenedores)

Las versiones siguen el formato de Home Assistant: **año.mes.número**. La primera
del mes es `AAAA.M.0` y cada nueva del mismo mes suma 1 (`2026.12.0`,
`2026.12.1`, luego `2027.1.0`). Las de prueba llevan `b0`, `b1`… y se publican
como *pre-release*.

1. Actualiza `version` en `custom_components/xiaomi_mosquito/manifest.json` y
   `CHANGELOG.md`.
2. Fusiona en `main` y lanza **Actions → Release → Run workflow** (o sube la
   etiqueta con la versión, p. ej. `2026.12.0`, sin `v`). El flujo crea la
   etiqueta y la release de GitHub con el zip de la integración.
