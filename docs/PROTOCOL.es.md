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

## Nube

* `/home/device_list` → `did`, `mac`, `token`
* `/v2/device/blt_get_beaconkey {"did","pdid":1}` → `beaconkey`
* `/miotspec/prop/get|set` → estado / órdenes vía hub
* `/v2/plugin/fetch_plugin` → plugin RN del dispositivo (contiene el comando
  GATT de encendido/apagado)
