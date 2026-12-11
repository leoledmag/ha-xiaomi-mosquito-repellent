"""Minimal asynchronous Xiaomi (Mi Home) cloud client.

Standalone on purpose (only ``aiohttp`` + standard library) so it can be used
both by Home Assistant and by the helper scripts in ``tools/``. The account
login (captcha, two-step verification, ``passToken`` renewal) lives in
``auth.py``.

It implements what Mi Home does for this device:

* encrypted (RC4) signed calls to ``api.io.mi.com/app``
* device list (gives the BLE token), ``blt_get_beaconkey`` (beacon key)
* MIoT spec property get / set (routed by Xiaomi to a BLE gateway/hub when
  the device is bound to one)
* ``/v2/plugin/fetch_plugin`` (download the official device plugin)
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

import aiohttp

from .auth import XiaomiAuth, XiaomiCredentials, mask, user_agent
from .exceptions import (
    XiaomiCloudApiError,
    XiaomiCloudAuthError,
    XiaomiCloudError,
    XiaomiConnectionError,
)

_LOGGER = logging.getLogger(__name__)

TIMEOUT = aiohttp.ClientTimeout(total=30)
CODE_AUTH = (2, 3)  # "auth err": serviceToken expired

CredentialsCallback = Callable[[XiaomiCredentials], Awaitable[None] | None]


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
    return base64.b64encode(_rc4_drop1024(base64.b64decode(password), payload.encode())).decode()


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


def api_base(region: str) -> str:
    """Return the API base URL for a server region."""
    region = (region or "cn").lower()
    if region == "cn":
        return "https://api.io.mi.com/app"
    return f"https://{region}.api.io.mi.com/app"


class XiaomiCloud:
    """Signed (RC4) calls to ``{region}.api.io.mi.com`` with automatic session renewal.

    Only the session credentials (``userId``/``passToken``/``ssecurity``/
    ``serviceToken``) are used: the password is never stored. When the
    ``serviceToken`` expires it is renewed with ``passToken``; if that fails a
    :class:`XiaomiCloudAuthError` is raised so Home Assistant can ask to log in again.
    """

    def __init__(
        self,
        session: aiohttp.ClientSession,
        credentials: XiaomiCredentials,
        region: str = "cn",
        on_credentials_updated: CredentialsCallback | None = None,
    ) -> None:
        self._session = session
        self.credentials = credentials
        self.region = region
        self._on_credentials_updated = on_credentials_updated
        self._agent = user_agent()
        self._relogin_lock = asyncio.Lock()

    async def refresh_session(self) -> None:
        """Renew ``serviceToken`` with ``passToken`` (raises XiaomiCloudAuthError)."""
        old_token = self.credentials.service_token
        async with self._relogin_lock:
            if self.credentials.service_token != old_token:
                return  # already renewed by another call
            auth = XiaomiAuth(self._session)
            self.credentials = await auth.login_with_token(
                self.credentials.user_id, self.credentials.pass_token
            )
            _LOGGER.debug("Xiaomi session renewed (userId=%s)", mask(self.credentials.user_id))
            if self._on_credentials_updated:
                res = self._on_credentials_updated(self.credentials)
                if asyncio.iscoroutine(res):
                    await res

    async def request(self, path: str, data: dict[str, Any], _retry: bool = True) -> Any:
        """Call an encrypted Mi Home API endpoint and return ``result``."""
        creds = self.credentials
        url = api_base(self.region) + path
        nonce = generate_nonce()
        snonce = signed_nonce(creds.ssecurity, nonce)
        params = {"data": json.dumps(data, separators=(",", ":"))}
        fields = generate_enc_params(url, "POST", snonce, nonce, params, creds.ssecurity)
        cookies = {
            "userId": creds.user_id,
            "cUserId": creds.c_user_id,
            "serviceToken": creds.service_token,
            "yetAnotherServiceToken": creds.service_token,
            "locale": "en_US",
            "channel": "MI_APP_STORE",
        }
        headers = {
            "Accept-Encoding": "identity",
            "User-Agent": self._agent,
            "Content-Type": "application/x-www-form-urlencoded",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
            "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items() if v),
        }
        try:
            async with self._session.post(
                url, data=fields, headers=headers, timeout=TIMEOUT
            ) as resp:
                text = await resp.text()
                status = resp.status
        except (aiohttp.ClientError, TimeoutError) as err:
            raise XiaomiConnectionError(f"Connection error with {url.split('/')[2]}") from err

        expired = status in (401, 403)
        payload: dict[str, Any] = {}
        if not expired:
            if status != 200:
                raise XiaomiCloudError(f"HTTP {status}")
            try:
                payload = json.loads(decrypt_rc4(snonce, text))
            except Exception:  # noqa: BLE001 - some errors come back in clear text
                try:
                    payload = json.loads(text)
                except ValueError as err:
                    raise XiaomiCloudError("Invalid API answer") from err
            expired = payload.get("code") in CODE_AUTH
        if expired:
            if not _retry:
                raise XiaomiCloudAuthError("The Xiaomi session has expired")
            await self.refresh_session()
            return await self.request(path, data, _retry=False)

        code = payload.get("code")
        if code not in (0, None):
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
                {
                    "fg": True,
                    "fetch_share": True,
                    "fetch_share_dev": True,
                    "limit": 300,
                    "app_ver": 7,
                },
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
