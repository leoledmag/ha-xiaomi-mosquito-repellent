<p align="center">
  <img src="assets/logo.png" alt="Xiaomi Mosquito Repellent (no oficial)" width="480">
</p>

# Xiaomi Mosquito Repellent para Home Assistant (no oficial)

[English](README.md) | **Español**

[![Abrir en HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=leoledmag&repository=ha-xiaomi-mosquito-repellent&category=integration)
[![Validate](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/validate.yml/badge.svg)](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/validate.yml)
[![Lint and tests](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/tests.yml/badge.svg)](https://github.com/leoledmag/ha-xiaomi-mosquito-repellent/actions/workflows/tests.yml)

> **Proyecto no oficial.** No está afiliado, autorizado ni respaldado por Xiaomi.
> "Xiaomi", "Mijia" y "Mi Home" son marcas de sus propietarios.

Integración personalizada (HACS) para el **Mijia Mosquito Repellent Smart Version
WX08ZM** (`zimi.mosq.v1`, "米家驱蚊器智能版").

Se basa en el funcionamiento de la app **Mi Home 11.10.701**: el protocolo de
login Bluetooth, el cifrado y los endpoints de la nube salen del análisis del APK
(ver [docs/PROTOCOL.md](docs/PROTOCOL.es.md)).

## Qué hace

| Función | Cómo | Estado |
| --- | --- | --- |
| Estado encendido/apagado | Anuncios BLE MiBeacon cifrados (pasivo, sin conectar) | ✅ |
| % de pastilla restante | Anuncios BLE (objeto 0x1005) | ✅ |
| Batería | Anuncios BLE (objeto 0x100A) | ✅ |
| Aviso "cambiar pastilla" | Umbral configurable | ✅ |
| Funciona con el Bluetooth del sistema **y con proxies ESPHome** | API Bluetooth de HA | ✅ |
| Claves automáticas (token BLE + beacon key) | Login en la cuenta Xiaomi | ✅ |
| Estado desde la nube / hub Xiaomi cuando no hay BLE | `miotspec/prop/get` | ✅ |
| Login Bluetooth con el token (como Mi Home) | Mi BLE *legacy auth* (RC4) | ✅ |
| Encender/apagar por Bluetooth | Escritura GATT tras el login | ⚠️ ver abajo |
| Encender/apagar por nube/hub | `miotspec/prop/set` (Xiaomi lo reenvía al hub) | ⚠️ ver abajo |

### Limitaciones reales (importante)

* **Nube / hub:** en la especificación MIoT oficial de `zimi.mosq.v1` la propiedad
  `on` (siid 4, piid 1) es **solo lectura/notificación**, y la configuración del
  producto en Mi Home tiene `bt_gateway: 0`. Es decir, Xiaomi **no** permite
  apagarlo a través de un hub. La integración lo intenta igualmente (modo
  `auto`/`cloud`) y, si Xiaomi lo rechaza, verás el error exacto. Lo que sí da el
  hub es el **estado** (que la integración lee cuando no oye el Bluetooth).
* **Bluetooth:** la autenticación (login con token) está implementada y probada
  contra la lógica del APK. El **comando concreto** de encendido/apagado no está
  en el APK: vive en el plugin React‑Native del dispositivo, que Mi Home descarga
  de Xiaomi la primera vez que abres el dispositivo. Por eso el comando es
  **configurable en Opciones** y la integración incluye herramientas para
  obtenerlo automáticamente desde tu cuenta (ver "Control por Bluetooth").

## Instalación

### HACS
1. HACS → Integraciones → ⋮ → *Repositorios personalizados*.
2. Añade la URL de este repositorio como **Integración**.
3. Instala *Xiaomi Mosquito Repellent (unofficial)* y reinicia Home Assistant.

O directamente con el botón **Abrir en HACS** de arriba. Desde Home Assistant 2026.11 HACS es el *Marketplace* integrado; el envío a la tienda por defecto se describe en [docs/PUBLISHING.es.md](docs/PUBLISHING.es.md).

### Manual
Copia `custom_components/xiaomi_mosquito` en `/config/custom_components/` y reinicia.

## Configuración

Requisitos: integración **Bluetooth** de HA activa (adaptador local o
[ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html)
con `active: true` para poder conectar).

El dispositivo aparece solo en *Dispositivos descubiertos*. Si no,
*Ajustes → Dispositivos y servicios → Añadir integración → Xiaomi Mosquito Repellent*.

1. **Cuenta Xiaomi (recomendado)**: usuario, contraseña y servidor (Europa = `de`).
   Se obtienen solos el token BLE, la beacon key y el `did`.
   - Si Xiaomi pide **verificación en dos pasos**, envía un código por SMS o
     correo y Home Assistant te lo pide directamente. Si pide un **captcha**, la
     imagen aparece en el formulario.
   - La **contraseña nunca se guarda**: solo se conserva la sesión (`passToken`),
     que se renueva sola. Si alguna vez caduca, Home Assistant muestra un aviso de
     *Volver a autenticar* y solo pide de nuevo la contraseña.
2. **Reutilizar la sesión de Xiaomi Cloud Camera** (solo aparece si tienes
   [ha-xiaomi-cloud-camera](https://github.com/leoledmag/ha-xiaomi-cloud-camera)
   configurada): copia su sesión de Xiaomi, así que no pide contraseña ni hace un
   nuevo inicio de sesión. Útil cuando Xiaomi bloquea temporalmente los inicios de
   sesión tras muchos intentos. La copia es independiente: cada integración
   renueva su propia sesión. También se ofrece al volver a autenticar.
3. **Manual**: MAC, token (24 hex) y beacon key (24 hex). Puedes sacarlos con
   `tools/xiaomi_cloud.py` o con Xiaomi‑cloud‑tokens‑extractor.

> ⚠️ El dispositivo debe seguir vinculado en Mi Home: el token y la beacon key
> son los de esa vinculación. La integración **nunca** hace el "registro" BLE
> (que desvincularía el dispositivo).

### Opciones
* **Modo de control**: `auto` (Bluetooth y si falla nube/hub), `ble`, `cloud`.
* **Consulta a la nube** (min): solo se usa cuando no llegan anuncios BLE.
* **Minutos sin anuncios** para marcar el Bluetooth como perdido.
* **Umbral pastilla baja**.
* **Comando Bluetooth de encendido**: UUID de característica + datos hex para
  encender / apagar + si se cifran con la sesión (RC4 con el token, igual que
  `encryptMessage` de Mi Home).

## Entidades

* `switch.<nombre>` – encendido (atributos: origen, último dato BLE/nube, error).
* `sensor` – pastilla restante (%), batería (%), RSSI, origen de datos, última actualización.
* `binary_sensor` – cambiar pastilla, Bluetooth al alcance.
* `button` – actualizar desde la nube, descubrimiento GATT (deshabilitado por defecto).

## Control por Bluetooth: obtener el comando

Todo se hace desde Home Assistant (Herramientas de desarrollador → Acciones):

1. `xiaomi_mosquito.fetch_plugin` → descarga el plugin oficial de `zimi.mosq.v1`
   desde tu cuenta a `/config/xiaomi_mosquito/plugin/`.
2. `xiaomi_mosquito.ble_discover` → conecta (adaptador o proxy), hace login con el
   token y devuelve la tabla GATT completa.
3. Con lo anterior se identifica la característica y los bytes de on/off
   (`tools/analyze_plugin.py /config/xiaomi_mosquito/plugin` lo busca
   automáticamente). Se prueban con `xiaomi_mosquito.ble_write` y se guardan en
   *Opciones*. Si me pasas la salida (o abres un issue), el comando quedará
   predefinido en la integración para todos.

Desde un PC también puedes usar:

```bash
pip install aiohttp cryptography bleak
python3 tools/xiaomi_cloud.py --region de --plugin
python3 tools/analyze_plugin.py wx08zm_plugin
python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <token> --dump
```

## Acciones (services)

| Acción | Descripción |
| --- | --- |
| `xiaomi_mosquito.ble_discover` | Login BLE + volcado GATT (devuelve respuesta) |
| `xiaomi_mosquito.ble_write` | Escritura directa en una característica (hex, opcionalmente cifrada) |
| `xiaomi_mosquito.fetch_plugin` | Descarga el plugin oficial de Mi Home |
| `xiaomi_mosquito.cloud_refresh` | Lee el estado guardado en la nube |

## Notas
* La integración oficial `xiaomi_ble` de HA también detecta este modelo (con la
  pastilla mal etiquetada como "temperatura"). Si usas esta, ignora/borra ese
  dispositivo en `xiaomi_ble` para no tenerlo duplicado.
* Proxies ESPHome: para el control/descubrimiento necesitan conexiones activas
  (`bluetooth_proxy: active: true`).

## Desarrollo

```bash
pip install -r requirements_test.txt
pytest -q    # protocolo + integración dentro de Home Assistant
```

## Créditos

* Inicio de sesión en la cuenta Xiaomi (captcha, verificación en dos pasos,
  renovación con `passToken`) tomado de
  [ha-xiaomi-cloud-camera](https://github.com/leoledmag/ha-xiaomi-cloud-camera),
  basado a su vez en [go2rtc](https://github.com/AlexxIT/go2rtc) (MIT, Alexey Khit)
  y [Xiaomi-cloud-tokens-extractor](https://github.com/PiotrMachowski/Xiaomi-cloud-tokens-extractor)
  (MIT, Piotr Machowski).

Las versiones siguen el formato de Home Assistant (**año.mes.número**, p. ej. `2026.12.0`); ver [CHANGELOG.md](CHANGELOG.md) y [CONTRIBUTING.es.md](CONTRIBUTING.es.md).

Licencia MIT. No afiliado con Xiaomi.
