# Protocolo del WX08ZM (`zimi.mosq.v1`)

[English](PROTOCOL.md) | **Español**

Fuente: Mi Home `com.xiaomi.smarthome` 11.10.701 (APK), clases descompiladas
con jadx, y la especificación MIoT pública.

## Producto (assets/device_config/plugin_config_cn-zh_cn)

```
model zimi.mosq.v1, pd_id 1034 (0x040A), pid 6 (BLE)
bt_is_secure 0  -> autenticación "legacy" (sin chip de seguridad)
bt_bind_style 2, bt_match 1, bt_gateway 0 (sin control vía gateway)
```

## Especificación MIoT

`urn:miot-spec-v2:device:mosquito-dispeller:0000A065:zimi-v1:1`

| siid | piid | propiedad | formato | acceso |
| --- | --- | --- | --- | --- |
| 2 | 1 | repellent-left-level | uint8 % | read, notify |
| 3 | 1 | battery-level | uint8 % | read, notify |
| 4 | 1 | on | bool | read, notify |

## MiBeacon

Servicio 0xFE95, MiBeacon v2/v3 cifrado (AES‑CCM, clave de 12 bytes que se
expande a 16 insertando `8d3d3c97` en la posición 6).

* nonce = `frctrl(2) + pid(2) + frame_cnt(1) + ext_cnt(3) + mac_invertida[0:5]`
* objeto `0x1005`: `[on/off, pastilla %]`
* objeto `0x100A`: `[batería %]`

## Login BLE legacy (`_m_j.rh2`)

Característica = `0000xxxx-0000-1000-8000-00805f9b34fb` dentro del servicio FE95.

1. notify en `0x0001`
2. escribir `00 bc 43 cd` (int `0xCD43BC00` LE) en `0x0010`
3. el dispositivo notifica `n` → `c = RC4(token, n)`; `sesión = token` con
   `sesión[0..3] ^= c[0..3]`
4. escribir `RC4(sesión, 09 ac bf 93)` en `0x0001`
5. el dispositivo notifica `m`; OK si `RC4(sesión, m)[0:4] == c9 58 9a 36`

`RC4` = `BLECipher.nativeEncrypt` de `libblecipher.so` (verificado emulando el
binario ARM64: RC4 estándar sin descarte).

El token es `Device.getToken()` de la lista de dispositivos de la nube
(`/home/device_list`), copiado por Mi Home a la caché BLE
(`bluetooth.model.OooO00o.o00000oO`).

El **registro** (`_m_j.zi2`, `0xDE85CA90`, mixA/mixB) genera un token nuevo y
no se usa nunca.

## Servicio Zimi (plugin de Mi Home)

Del plugin React-Native de `zimi.mosq.v1` (plugin 1000054, versión 155,
`main.bundle`). Servicio `0000fe01-0000-1000-8000-00805f9b34fb`; sus
características repiten los ids de 16 bits del servicio de Xiaomi, así que
`0x0001` existe dos veces y hay que buscarla dentro de su servicio. El plugin se
conecta con el login legacy de arriba y después lee/escribe bytes **sin cifrar**:

| Caract. | Contenido | Acceso |
| --- | --- | --- |
| `0x0001` | `[estado, retardo_lo, retardo_hi]`; estado 0 = apagado, 1 = encendido (3 también se muestra como encendido) | lectura, escritura, notificación |
| `0x0002` | `[batería %, pastilla %, motor]` | lectura, notificación |
| `0x0003` | elegir posición de programación (0-10) | escritura |
| `0x0004` | contenido `[activa, repetición, h_ini, m_ini, h_fin, m_fin]`, UTC; activa 1 = sí, 0 = pausa, `0xFF` = borrar; repetición máscara de días (dom 1, lun 2 … sáb 64) o `0xFF` una vez | lectura, escritura |
| `0x0006` | 11 bytes, `activa` de cada posición o `0xFF` si está libre | lectura, notificación |
| `0x0005` | hora Unix, 4 bytes LE | escritura |

Las posiciones 0-9 son programaciones de la app y la 10 es la "programación del
botón" (10 h diarias). El plugin escribe la hora (`0x0005`) al conectarse. El
retardo de `0x0001` son los minutos hasta el siguiente cambio programado.

Encender/apagar (`onOpen2Close`): escribir `[1 o 0] + retardo (LE16)` en `0x0001`,
manteniendo el retardo leído del aparato. La OTA usa el servicio
`00010203-0405-0607-0809-0a0b0c0d1912`.

## Nube

* `/home/device_list` → `did`, `mac`, `token`
* `/v2/device/blt_get_beaconkey {"did","pdid":1}` → `beaconkey`
* `/miotspec/prop/get|set` → estado / órdenes vía hub
* `/v2/plugin/fetch_plugin` → plugin RN del dispositivo (contiene el comando
  GATT de encendido/apagado)
