"""Xiaomi account login (account.xiaomi.com).

Taken from ha-xiaomi-cloud-camera (https://github.com/leoledmag/ha-xiaomi-cloud-camera),
whose flow is ported from go2rtc ``pkg/xiaomi/cloud.go`` (MIT, (c) 2022 Alexey Khit)
and Xiaomi-cloud-tokens-extractor (MIT, (c) 2020 Piotr Machowski):

1. ``serviceLogin`` -> ``_sign``/``qs``/``callback``.
2. ``serviceLoginAuth2`` with user + MD5(password). Possible answers:
   - ``location`` -> login OK, the redirect chain is followed to get
     ``serviceToken``, ``userId`` and ``ssecurity``.
   - ``captchaUrl`` -> a captcha must be solved and the login repeated.
   - ``notificationUrl`` -> two-step verification (code by SMS or email).
3. With ``userId`` + ``passToken`` the session is renewed without the password.

Passwords, tokens and codes are never logged.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import secrets
import string
from dataclasses import asdict, dataclass
from http.cookies import SimpleCookie
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse

import aiohttp

from .exceptions import (
    XiaomiCaptchaRequired,
    XiaomiCloudError,
    XiaomiConnectionError,
    XiaomiVerificationRequired,
)
from .exceptions import XiaomiCloudAuthError as XiaomiAuthError

_LOGGER = logging.getLogger(__name__)

ACCOUNT_URL = "https://account.xiaomi.com"
DEFAULT_SID = "xiaomiio"
LOGIN_PREFIX = "&&&START&&&"
MAX_REDIRECTS = 10
WRONG_PASSWORD_CODES = {70016}
VERIFY_FLAGS = {4: "phone", 8: "email"}
TIMEOUT = aiohttp.ClientTimeout(total=20)


@dataclass
class XiaomiCredentials:
    """Session credentials (stored in the config entry; the password never is)."""

    user_id: str
    pass_token: str
    ssecurity: str
    service_token: str
    c_user_id: str = ""

    def as_dict(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> XiaomiCredentials:
        return cls(
            user_id=str(data["user_id"]),
            pass_token=data["pass_token"],
            ssecurity=data["ssecurity"],
            service_token=data["service_token"],
            c_user_id=data.get("c_user_id", ""),
        )


def _random_string(length: int) -> str:
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


def user_agent() -> str:
    letters = "".join(secrets.choice(string.ascii_lowercase) for _ in range(18))
    agent_id = "".join(secrets.choice("ABCDE") for _ in range(13))
    return f"{letters}-{agent_id} APP/com.xiaomi.mihome APPV/10.5.201"


def parse_login_json(text: str) -> dict[str, Any]:
    """account.xiaomi.com answers start with ``&&&START&&&``."""
    text = text.strip()
    if text.startswith(LOGIN_PREFIX):
        text = text[len(LOGIN_PREFIX) :]
    try:
        data = json.loads(text)
    except ValueError as err:
        raise XiaomiCloudError("Invalid login answer") from err
    if not isinstance(data, dict):
        raise XiaomiCloudError("Invalid login answer")
    return data


def _cookies(resp: aiohttp.ClientResponse) -> dict[str, str]:
    jar: SimpleCookie = SimpleCookie()
    for header in resp.headers.getall("Set-Cookie", []):
        try:
            jar.load(header)
        except Exception:  # noqa: BLE001 - malformed cookies are ignored
            continue
    return {k: v.value for k, v in jar.items()}


def _cookie_header(cookies: dict[str, str]) -> str:
    return "; ".join(f"{k}={v}" for k, v in cookies.items() if v)


class XiaomiAuth:
    """Login state machine. One instance per login attempt."""

    def __init__(self, session: aiohttp.ClientSession, sid: str = DEFAULT_SID) -> None:
        self._session = session
        self._sid = sid
        self._device_id = _random_string(16)
        self._ua = user_agent()
        # Temporary state (memory only) while the login flow runs.
        self._username: str | None = None
        self._password_hash: str | None = None
        self._captcha_code: str | None = None
        self._ick: str | None = None
        self._flag: int | None = None
        self._identity_session: str | None = None
        self._user_id: str | None = None
        self._pass_token: str | None = None
        self._ssecurity: str | None = None

    # ------------------------------------------------------------------ HTTP

    async def _request(
        self,
        method: str,
        url: str,
        *,
        cookies: dict[str, str] | None = None,
        data: dict[str, str] | None = None,
    ) -> tuple[aiohttp.ClientResponse, bytes]:
        headers = {"User-Agent": self._ua}
        if cookies:
            headers["Cookie"] = _cookie_header(cookies)
        try:
            async with self._session.request(
                method,
                url,
                data=data,
                headers=headers,
                allow_redirects=False,
                timeout=TIMEOUT,
            ) as resp:
                body = await resp.read()
                return resp, body
        except (aiohttp.ClientError, TimeoutError) as err:
            raise XiaomiConnectionError(f"Connection error with {urlparse(url).netloc}") from err

    # ----------------------------------------------------------------- Login

    async def login(self, username: str, password: str) -> XiaomiCredentials:
        self._username = username
        self._password_hash = hashlib.md5(password.encode()).hexdigest().upper()
        return await self._login_auth2()

    async def _login_auth2(self) -> XiaomiCredentials:
        assert self._username and self._password_hash
        _, body = await self._request(
            "GET",
            f"{ACCOUNT_URL}/pass/serviceLogin?{urlencode({'_json': 'true', 'sid': self._sid})}",
        )
        step1 = parse_login_json(body.decode(errors="replace"))

        form = {
            "_json": "true",
            "hash": self._password_hash,
            "sid": step1.get("sid") or self._sid,
            "callback": step1.get("callback", ""),
            "_sign": step1.get("_sign", ""),
            "qs": step1.get("qs", ""),
            "user": self._username,
        }
        cookies = {"deviceId": self._device_id}
        if self._captcha_code:
            form["captCode"] = self._captcha_code
            cookies["ick"] = self._ick or ""
            self._captcha_code = None

        _resp, body = await self._request(
            "POST", f"{ACCOUNT_URL}/pass/serviceLoginAuth2", cookies=cookies, data=form
        )
        data = parse_login_json(body.decode(errors="replace"))

        captcha_url = data.get("captchaUrl") or data.get("captchaURL")
        if captcha_url:
            await self._raise_captcha(captcha_url)

        notification_url = data.get("notificationUrl")
        if notification_url:
            await self._start_verification(notification_url)

        location = data.get("location")
        if not location:
            code = data.get("code")
            if code in WRONG_PASSWORD_CODES:
                raise XiaomiAuthError("Wrong username or password")
            raise XiaomiCloudError(f"Login rejected (code={code}, desc={data.get('desc')})")

        self._user_id = str(data.get("userId") or "")
        self._pass_token = data.get("passToken")
        self._ssecurity = data.get("ssecurity")
        return await self._finish_auth(location)

    async def login_with_token(self, user_id: str, pass_token: str) -> XiaomiCredentials:
        """Renew the session with ``passToken`` (no password)."""
        url = f"{ACCOUNT_URL}/pass/serviceLogin?{urlencode({'_json': 'true', 'sid': self._sid})}"
        _, body = await self._request(
            "GET", url, cookies={"userId": user_id, "passToken": pass_token}
        )
        data = parse_login_json(body.decode(errors="replace"))
        location = data.get("location")
        if not location or not data.get("ssecurity"):
            raise XiaomiAuthError("passToken expired or invalid")
        self._user_id = user_id
        self._pass_token = data.get("passToken") or pass_token
        self._ssecurity = data["ssecurity"]
        return await self._finish_auth(location)

    # --------------------------------------------------------------- Captcha

    async def _raise_captcha(self, captcha_url: str) -> None:
        resp, body = await self._request("GET", urljoin(ACCOUNT_URL, captcha_url))
        self._ick = _cookies(resp).get("ick", "")
        raise XiaomiCaptchaRequired(body, resp.headers.get("Content-Type", "image/jpeg"))

    async def submit_captcha(self, code: str) -> XiaomiCredentials:
        if self._ick is None:
            raise XiaomiCloudError("No captcha pending")
        self._captcha_code = code.strip()
        if self._flag is not None:
            # Captcha requested during two-step verification.
            await self._send_ticket()
        return await self._login_auth2()

    # ------------------------------------------------- Two-step verification

    def _verify_name(self) -> str:
        return "Phone" if self._flag == 4 else "Email"

    async def _start_verification(self, notification_url: str) -> None:
        list_url = notification_url.replace("/fe/service/identity/authStart", "/identity/list")
        resp, body = await self._request("GET", list_url)
        data = parse_login_json(body.decode(errors="replace"))
        flag = data.get("flag")
        if flag not in VERIFY_FLAGS:
            raise XiaomiCloudError(f"Unsupported verification method (flag={flag})")
        self._flag = flag
        self._identity_session = _cookies(resp).get("identity_session", "")
        await self._send_ticket()

    async def _send_ticket(self) -> None:
        name = self._verify_name()
        cookies = {"identity_session": self._identity_session or ""}
        _, body = await self._request(
            "GET",
            f"{ACCOUNT_URL}/identity/auth/verify{name}?{urlencode({'_flag': self._flag, '_json': 'true'})}",
            cookies=cookies,
        )
        info = parse_login_json(body.decode(errors="replace"))
        target = info.get("maskedPhone") or info.get("maskedEmail") or ""

        form = {"_json": "true", "icode": self._captcha_code or "", "retry": "0"}
        if self._captcha_code:
            cookies["ick"] = self._ick or ""
            self._captcha_code = None
        _, body = await self._request(
            "POST", f"{ACCOUNT_URL}/identity/auth/send{name}Ticket", cookies=cookies, data=form
        )
        data = parse_login_json(body.decode(errors="replace"))
        captcha_url = data.get("captchaUrl") or data.get("captchaURL")
        if captcha_url:
            await self._raise_captcha(captcha_url)
        if data.get("code") not in (0, None):
            raise XiaomiCloudError(f"Could not send the code (code={data.get('code')})")
        raise XiaomiVerificationRequired(VERIFY_FLAGS[self._flag or 8], target)

    async def submit_verification(self, ticket: str) -> XiaomiCredentials:
        if self._flag is None:
            raise XiaomiCloudError("No verification pending")
        query = urlencode(
            {"_flag": self._flag, "ticket": ticket.strip(), "trust": "false", "_json": "true"}
        )
        _, body = await self._request(
            "POST",
            f"{ACCOUNT_URL}/identity/auth/verify{self._verify_name()}?{query}",
            cookies={"identity_session": self._identity_session or ""},
        )
        data = parse_login_json(body.decode(errors="replace"))
        location = data.get("location")
        if not location:
            raise XiaomiAuthError("Wrong or expired verification code")
        try:
            return await self._finish_auth(location)
        except _MissingServiceToken:
            # Verification may return passToken without serviceToken: retry with the token.
            if not (self._user_id and self._pass_token):
                raise XiaomiAuthError("Verification returned no credentials") from None
            return await self.login_with_token(self._user_id, self._pass_token)

    # ---------------------------------------------------------------- Finish

    async def _finish_auth(self, location: str, follow_skip: bool = True) -> XiaomiCredentials:
        url = location
        service_token = ""
        c_user_id = ""
        final_url = url
        for _ in range(MAX_REDIRECTS):
            resp, _ = await self._request("GET", url)
            final_url = url
            cookies = _cookies(resp)
            self._user_id = cookies.get("userId") or self._user_id
            c_user_id = cookies.get("cUserId") or c_user_id
            service_token = cookies.get("serviceToken") or service_token
            self._pass_token = cookies.get("passToken") or self._pass_token
            pragma = resp.headers.get("Extension-Pragma")
            if pragma:
                with contextlib.suppress(ValueError):
                    self._ssecurity = json.loads(pragma).get("ssecurity") or self._ssecurity
            if resp.status in (301, 302, 303, 307, 308) and resp.headers.get("Location"):
                url = urljoin(url, resp.headers["Location"])
                continue
            if resp.status != 200:
                raise XiaomiCloudError(f"Login ended with HTTP status {resp.status}")
            break
        else:
            raise XiaomiCloudError("Too many redirects during login")

        skip = parse_qs(urlparse(final_url).query).get("skipUrl")
        if follow_skip and skip:
            return await self._finish_auth(urljoin(final_url, skip[0]), follow_skip=False)

        if not self._user_id or not self._pass_token:
            raise XiaomiAuthError("userId or passToken missing in the answer")
        if not service_token:
            raise _MissingServiceToken
        if not self._ssecurity:
            raise XiaomiCloudError("ssecurity missing in the answer")

        creds = XiaomiCredentials(
            user_id=self._user_id,
            pass_token=self._pass_token,
            ssecurity=self._ssecurity,
            service_token=service_token,
            c_user_id=c_user_id,
        )
        self._clear_state()
        _LOGGER.debug("Xiaomi login completed for userId=%s", mask(creds.user_id))
        return creds

    def _clear_state(self) -> None:
        self._password_hash = None
        self._captcha_code = None
        self._ick = None
        self._flag = None
        self._identity_session = None


class _MissingServiceToken(XiaomiAuthError):
    """Internal: the final redirect carried no serviceToken."""


def mask(value: str | None, keep: int = 2) -> str:
    """Mask identifiers for logs (``12345678`` -> ``12****78``)."""
    if not value:
        return ""
    value = str(value)
    if len(value) <= keep * 2:
        return "*" * len(value)
    return value[:keep] + "*" * (len(value) - keep * 2) + value[-keep:]
