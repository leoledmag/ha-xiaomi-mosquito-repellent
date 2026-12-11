"""Minimal asynchronous Xiaomi (Mi Home) cloud client.

Standalone on purpose (only ``aiohttp`` + standard library) so it can be used
both by Home Assistant and by the helper scripts in ``tools/``.

It implements what Mi Home does for this device:

* account login (``serviceLogin`` / ``serviceLoginAuth2``) -> ``serviceToken``
* encrypted (RC4) signed calls to ``api.io.mi.com/app``
* device list (gives the BLE token), ``blt_get_beaconkey`` (beacon key)
* MIoT spec property get / set (routed by Xiaomi to a BLE gateway/hub when
  the device is bound to one)
* ``/v2/plugin/fetch_plugin`` (download the official device plugin)
"""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import os
import random
import string
import time
from typing import Any

import aiohttp

_LOGGER = logging.getLogger(__name__)

ACCOUNT_URL = "https://account.xiaomi.com/pass"
TIMEOUT = aiohttp.ClientTimeout(total=30)


class XiaomiCloudError(Exception):
    """Generic cloud failure."""


class XiaomiCloudAuthError(XiaomiCloudError):
    """Wrong username / password."""


class XiaomiCloudVerificationRequired(XiaomiCloudError):
    """Xiaomi requires an extra verification step in a browser (2FA/captcha)."""

    def __init__(self, url: str, kind: str = "2fa") -> None:
        super().__init__(f"Verification required ({kind}): {url}")
        self.url = url
        self.kind = kind


class XiaomiCloudApiError(XiaomiCloudError):
    """The API answered with an error code."""

    def __init__(self, code: int | None, message: str) -> None:
        super().__init__(f"Xiaomi cloud error {code}: {message}")
        self.code = code


def _rc4_drop1024(key: bytes, data: bytes) -> bytes:
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray()
    for n in range(1024 + len(data)):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        if n >= 1024:
            out.append(data[n - 1024] ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def generate_nonce(millis: int | None = None) -> str:
    """Return a Mi Home style nonce."""
    if millis is None:
        millis = int(time.time() * 1000)
    raw = os.urandom(8) + int(millis / 60000).to_bytes(4, "big")
    return base64.b64encode(raw).decode()


def signed_nonce(ssecurity: str, nonce: str) -> str:
    """Return the signed nonce used as RC4 key."""
    digest = hashlib.sha256(base64.b64decode(ssecurity) + base64.b64decode(nonce))
    return base64.b64encode(digest.digest()).decode()


def encrypt_rc4(password: str, payload: str) -> str:
    """Encrypt a parameter (base64 key, RC4-drop1024)."""
    return base64.b64encode(
        _rc4_drop1024(base64.b64decode(password), payload.encode())
    ).decode()


def decrypt_rc4(password: str, payload: str | bytes) -> bytes:
    """Decrypt an API answer."""
    return _rc4_drop1024(base64.b64decode(password), base64.b64decode(payload))


def enc_signature(url: str, method: str, snonce: str, params: dict[str, str]) -> str:
    """Return the SHA1 signature of an encrypted request."""
    parts = [method.upper(), url.split("com")[1].replace("/app/", "/")]
    parts.extend(f"{k}={v}" for k, v in params.items())
    parts.append(snonce)
    return base64.b64encode(hashlib.sha1("&".join(parts).encode()).digest()).decode()


def generate_enc_params(
    url: str, method: str, snonce: str, nonce: str, params: dict[str, str], ssecurity: str
) -> dict[str, str]:
    """Encrypt and sign request parameters like Mi Home does."""
    params = dict(params)
    params["rc4_hash__"] = enc_signature(url, method, snonce, params)
    for key, value in params.items():
        params[key] = encrypt_rc4(snonce, value)
    params["signature"] = enc_signature(url, method, snonce, params)
    params["ssecurity"] = ssecurity
    params["_nonce"] = nonce
    return params


def random_device_id() -> str:
    """Return a random 'phone' id (kept stable to avoid repeated 2FA)."""
    return "".join(random.choices(string.ascii_lowercase, k=16))


def api_base(region: str) -> str:
    """Return the API base URL for a server region."""
    region = (region or "cn").lower()
    if region == "cn":
        return "https://api.io.mi.com/app"
    return f"https://{region}.api.io.mi.com/app"


def _parse_account_json(text: str) -> dict[str, Any]:
    return json.loads(text.replace("&&&START&&&", "", 1))


class XiaomiCloud:
    """Xiaomi cloud client."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        region: str = "cn",
        device_id: str | None = None,
        auth: dict[str, Any] | None = None,
    ) -> None:
        self._session = session
        self.username = username
        self._password = password
        self.region = region
        self.device_id = device_id or random_device_id()
        self._agent = (
            f"Android-7.1.1-1.0.0-ONEPLUS A3010-136-{self.device_id.upper()} "
            "APP/xiaomi.smarthome APPV/62830"
        )
        auth = auth or {}
        self.user_id: str | None = auth.get("user_id")
        self.ssecurity: str | None = auth.get("ssecurity")
        self.service_token: str | None = auth.get("service_token")

    # ------------------------------------------------------------------ auth
    @property
    def auth_data(self) -> dict[str, Any]:
        """Return the cached login data (stored in the config entry)."""
        return {
            "user_id": self.user_id,
            "ssecurity": self.ssecurity,
            "service_token": self.service_token,
        }

    @property
    def logged_in(self) -> bool:
        """Return True when a session is available."""
        return bool(self.user_id and self.ssecurity and self.service_token)

    def _login_cookies(self) -> dict[str, str]:
        return {"sdkVersion": "accountsdk-18.8.15", "deviceId": self.device_id}

    async def login(self) -> None:
        """Log in and obtain ssecurity + serviceToken."""
        headers = {
            "User-Agent": self._agent,
            "Content-Type": "application/x-www-form-urlencoded",
        }
        jar = aiohttp.CookieJar(unsafe=True)
        async with aiohttp.ClientSession(cookie_jar=jar, timeout=TIMEOUT) as http:
            cookies = {"userId": self.username, **self._login_cookies()}
            async with http.get(
                f"{ACCOUNT_URL}/serviceLogin",
                params={"sid": "xiaomiio", "_json": "true"},
                headers=headers,
                cookies=cookies,
            ) as resp:
                if resp.status != 200:
                    raise XiaomiCloudError(f"serviceLogin HTTP {resp.status}")
                step1 = _parse_account_json(await resp.text())
            sign = step1.get("_sign", "")

            fields = {
                "sid": "xiaomiio",
                "hash": hashlib.md5(self._password.encode()).hexdigest().upper(),
                "callback": "https://sts.api.io.mi.com/sts",
                "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
                "user": self.username,
                "_sign": sign,
                "_json": "true",
            }
            async with http.post(
                f"{ACCOUNT_URL}/serviceLoginAuth2",
                params=fields,
                headers=headers,
                cookies=self._login_cookies(),
            ) as resp:
                if resp.status != 200:
                    raise XiaomiCloudError(f"serviceLoginAuth2 HTTP {resp.status}")
                step2 = _parse_account_json(await resp.text())

            if step2.get("notificationUrl"):
                url = step2["notificationUrl"]
                if url.startswith("/"):
                    url = "https://account.xiaomi.com" + url
                raise XiaomiCloudVerificationRequired(url, "2fa")
            if step2.get("captchaUrl"):
                url = step2["captchaUrl"]
                if url.startswith("/"):
                    url = "https://account.xiaomi.com" + url
                raise XiaomiCloudVerificationRequired(url, "captcha")
            if not step2.get("ssecurity") or not step2.get("location"):
                raise XiaomiCloudAuthError(
                    step2.get("desc") or step2.get("description") or "Invalid credentials"
                )

            self.ssecurity = step2["ssecurity"]
            self.user_id = str(step2.get("userId"))
            location = step2["location"]

            async with http.get(location, headers=headers, allow_redirects=True) as resp:
                token = resp.cookies.get("serviceToken")
                service_token = token.value if token else None
                if not service_token:
                    for hist in resp.history:
                        cookie = hist.cookies.get("serviceToken")
                        if cookie:
                            service_token = cookie.value
                if not service_token:
                    for cookie in jar:
                        if cookie.key == "serviceToken":
                            service_token = cookie.value
            if not service_token:
                raise XiaomiCloudError("No serviceToken received")
            self.service_token = service_token
        _LOGGER.debug("Logged in to Xiaomi cloud as user %s", self.user_id)

    # ------------------------------------------------------------------- api
    async def request(self, path: str, data: dict[str, Any], _retry: bool = True) -> Any:
        """Call an encrypted Mi Home API endpoint and return ``result``."""
        if not self.logged_in:
            await self.login()
        url = api_base(self.region) + path
        nonce = generate_nonce()
        snonce = signed_nonce(self.ssecurity or "", nonce)
        params = {"data": json.dumps(data, separators=(",", ":"))}
        fields = generate_enc_params(url, "POST", snonce, nonce, params, self.ssecurity or "")
        headers = {
            "Accept-Encoding": "identity",
            "User-Agent": self._agent,
            "Content-Type": "application/x-www-form-urlencoded",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
        }
        cookies = {
            "userId": str(self.user_id),
            "yetAnotherServiceToken": self.service_token or "",
            "serviceToken": self.service_token or "",
            "locale": "en_GB",
            "timezone": "GMT+01:00",
            "is_daylight": "0",
            "dst_offset": "0",
            "channel": "MI_APP_STORE",
        }
        cookie_header = "; ".join(f"{k}={v}" for k, v in cookies.items())
        headers["Cookie"] = cookie_header
        async with self._session.post(url, data=fields, headers=headers, timeout=TIMEOUT) as resp:
            text = await resp.text()
            status = resp.status
        if status in (401, 403):
            if _retry:
                self.service_token = None
                await self.login()
                return await self.request(path, data, _retry=False)
            raise XiaomiCloudAuthError(f"HTTP {status}")
        if status != 200:
            raise XiaomiCloudError(f"HTTP {status}: {text[:200]}")
        try:
            payload = json.loads(decrypt_rc4(snonce, text))
        except Exception:  # noqa: BLE001 - some errors come back in clear text
            try:
                payload = json.loads(text)
            except ValueError as err:
                raise XiaomiCloudError(f"Invalid answer: {text[:200]}") from err
        code = payload.get("code")
        if code not in (0, None):
            if code in (2, 3) and _retry:  # auth expired
                self.service_token = None
                await self.login()
                return await self.request(path, data, _retry=False)
            raise XiaomiCloudApiError(code, str(payload.get("message")))
        return payload.get("result")

    async def get_devices(self) -> list[dict[str, Any]]:
        """Return every device of the account (own and shared homes)."""
        devices: dict[str, dict[str, Any]] = {}
        result = await self.request(
            "/home/device_list",
            {
                "getVirtualModel": True,
                "getHuamiDevices": 1,
                "get_split_device": False,
                "support_smart_home": True,
            },
        )
        for dev in (result or {}).get("list") or []:
            devices[str(dev.get("did"))] = dev
        # Devices living in other homes (newer accounts)
        try:
            homes = await self.request(
                "/v2/homeroom/gethome",
                {"fg": True, "fetch_share": True, "fetch_share_dev": True, "limit": 300, "app_ver": 7},
            )
            for home in (homes or {}).get("homelist") or []:
                res = await self.request(
                    "/v2/home/home_device_list",
                    {
                        "home_owner": home.get("uid"),
                        "home_id": int(home.get("id")),
                        "limit": 200,
                        "get_split_device": True,
                        "support_smart_home": True,
                    },
                )
                for dev in (res or {}).get("device_info") or []:
                    devices.setdefault(str(dev.get("did")), dev)
        except XiaomiCloudError as err:
            _LOGGER.debug("Home device list not available: %s", err)
        return list(devices.values())

    async def get_beaconkey(self, did: str) -> str | None:
        """Return the BLE beacon key of a device."""
        result = await self.request("/v2/device/blt_get_beaconkey", {"did": did, "pdid": 1})
        return (result or {}).get("beaconkey")

    async def get_props(self, did: str, props: list[tuple[int, int]]) -> dict[tuple[int, int], Any]:
        """Read MIoT spec properties (values cached by Xiaomi from the hub/app)."""
        result = await self.request(
            "/miotspec/prop/get",
            {"datasource": 1, "params": [{"did": did, "siid": s, "piid": p} for s, p in props]},
        )
        values: dict[tuple[int, int], Any] = {}
        for item in result or []:
            if item.get("code", 0) == 0 and "value" in item:
                values[(item["siid"], item["piid"])] = item["value"]
        return values

    async def set_prop(self, did: str, siid: int, piid: int, value: Any) -> Any:
        """Write a MIoT spec property (Xiaomi forwards it to a gateway/hub)."""
        result = await self.request(
            "/miotspec/prop/set",
            {"params": [{"did": did, "siid": siid, "piid": piid, "value": value}]},
        )
        for item in result or []:
            code = item.get("code", 0)
            if code not in (0, 1):
                raise XiaomiCloudApiError(code, f"set siid={siid} piid={piid} rejected")
        return result

    async def is_device_online(self, did: str) -> bool | None:
        """Return the online flag of a device (BLE: seen by a gateway recently)."""
        for dev in await self.get_devices():
            if str(dev.get("did")) == str(did):
                return bool(dev.get("isOnline"))
        return None

    async def fetch_plugin(self, model: str) -> Any:
        """Return the download information of the official Mi Home plugin."""
        return await self.request(
            "/v2/plugin/fetch_plugin",
            {
                "latest_req": {
                    "api_version": 10070,
                    "app_platform": "android",
                    "app_version": "11.10.701",
                    "package_type": "",
                    "plugins": [{"model": model, "version": 0}],
                }
            },
        )
