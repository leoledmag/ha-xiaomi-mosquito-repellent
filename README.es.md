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
| Encender/apagar por Bluetooth | Servicio Zimi `0xFE01`, característica `0x0001` (del plugin de Mi Home) | ✅ |
| Leer el estado por Bluetooth a demanda | Características `0x0001` y `0x0002` | ✅ |
| Encender/apagar por nube/hub | `miotspec/prop/set` | ❌ Xiaomi lo rechaza (ver abajo) |

### Limitaciones reales (importante)

* **Nube / hub:** en la especificación MIoT oficial de `zimi.mosq.v1` la propiedad
  `on` (siid 4, piid 1) es **solo lectura/notificación**, y la configuración del
  producto en Mi Home tiene `bt_gateway: 0`. Xiaomi rechaza la orden (error
  `-704030023`), así que **encender/apagar necesita Bluetooth** (adaptador del
  sistema o un proxy ESPHome al alcance). La nube/hub sigue dando el **estado**
  cuando no se oye el Bluetooth.
* **Bluetooth:** el aparato solo anuncia el encendido y la pastilla cuando
  cambian. Si aún no se conocen, la integración los pide a la nube, y el botón
  *Leer por Bluetooth* los lee directamente.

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

## Control por Bluetooth

El comando de encendido/apagado sale del plugin oficial de Mi Home para
`zimi.mosq.v1` (plugin 1000054, versión 155) y viene incluido: no hay que
configurar nada. Home Assistant se conecta (adaptador o proxy ESPHome, que debe
admitir conexiones activas), inicia sesión con el token BLE como Mi Home, escribe
el comando y vuelve a leer el estado. Detalles en
[docs/PROTOCOL.es.md](docs/PROTOCOL.es.md).

En *Opciones* se puede seguir poniendo una característica y unos bytes propios,
para otras versiones de firmware; déjalos vacíos para usar el comando incluido.

Herramientas para inspeccionar un aparato:

```bash
pip install aiohttp cryptography bleak
python3 tools/xiaomi_cloud.py --region de --plugin
python3 tools/analyze_plugin.py wx08zm_plugin
python3 tools/ble_probe.py AA:BB:CC:DD:EE:FF --token <token> --dump
```

## Acciones (services)

| Acción | Descripción |
| --- | --- |
| `xiaomi_mosquito.ble_read` | Lee encendido, pastilla y batería por Bluetooth (devuelve respuesta) |
| `xiaomi_mosquito.ble_discover` | Login BLE + volcado GATT (devuelve respuesta) |
| `xiaomi_mosquito.ble_write` | Escritura directa en una característica (hex, opcionalmente cifrada; `service` si el UUID se repite) |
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
