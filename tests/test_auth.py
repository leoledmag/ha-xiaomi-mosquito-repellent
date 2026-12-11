"""Xiaomi account login with simulated answers (ported from ha-xiaomi-cloud-camera)."""

from __future__ import annotations

import json
import re

import aiohttp
import pytest
from aioresponses import aioresponses

from wx08zm.auth import XiaomiAuth, mask, parse_login_json
from wx08zm.exceptions import (
    XiaomiCaptchaRequired,
    XiaomiVerificationRequired,
)
from wx08zm.exceptions import XiaomiCloudAuthError as XiaomiAuthError

SERVICE_LOGIN = re.compile(r"^https://account\.xiaomi\.com/pass/serviceLogin\?.*$")
AUTH2 = "https://account.xiaomi.com/pass/serviceLoginAuth2"
STS = "https://sts.api.io.mi.com/sts?d=abc"


def login_body(data: dict) -> str:
    return "&&&START&&&" + json.dumps(data)


def mock_step1(m: aioresponses) -> None:
    m.get(
        SERVICE_LOGIN,
        body=login_body({"qs": "%3Fsid", "_sign": "sign", "sid": "xiaomiio", "callback": "cb"}),
    )


def mock_sts(m: aioresponses, url: str = STS) -> None:
    m.get(
        url,
        status=200,
        headers={
            "Set-Cookie": "serviceToken=SERVICE_TOKEN; Path=/",
        },
        body="ok",
    )


@pytest.fixture
async def session():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as s:
        yield s


def test_parse_login_json_prefix() -> None:
    assert parse_login_json('&&&START&&&{"code":0}') == {"code": 0}
    assert parse_login_json('{"code":1}') == {"code": 1}


def test_mask() -> None:
    assert mask("1234567890") == "12******90"
    assert mask("123") == "***"
    assert mask(None) == ""


async def test_login_success(session) -> None:
    with aioresponses() as m:
        mock_step1(m)
        m.post(
            AUTH2,
            body=login_body(
                {
                    "code": 0,
                    "userId": 123456,
                    "ssecurity": "U1NFQ1VSSVRZMTIzNDU2Nw==",
                    "passToken": "PASS",
                    "location": STS,
                }
            ),
        )
        mock_sts(m)
        creds = await XiaomiAuth(session).login("user@example.com", "secret")

    assert creds.user_id == "123456"
    assert creds.pass_token == "PASS"
    assert creds.service_token == "SERVICE_TOKEN"
    assert creds.ssecurity == "U1NFQ1VSSVRZMTIzNDU2Nw=="


async def test_login_sends_md5_hash_not_password(session) -> None:
    with aioresponses() as m:
        mock_step1(m)
        m.post(AUTH2, body=login_body({"code": 70016, "desc": "wrong"}))
        with pytest.raises(XiaomiAuthError):
            await XiaomiAuth(session).login("user", "secret")
        (_key, calls) = next((k, v) for k, v in m.requests.items() if k[0] == "POST")
        form = calls[0].kwargs["data"]
        assert "secret" not in json.dumps(form)
        assert form["hash"] == "5EBE2294ECD0E0F08EAB7690D2A6EE69"  # MD5("secret")


async def test_login_follows_redirects_and_extension_pragma(session) -> None:
    with aioresponses() as m:
        mock_step1(m)
        m.post(AUTH2, body=login_body({"code": 0, "location": "https://account.xiaomi.com/end"}))
        m.get(
            "https://account.xiaomi.com/end",
            status=302,
            headers={
                "Location": STS,
                "Extension-Pragma": json.dumps({"ssecurity": "AAAA"}),
                "Set-Cookie": "userId=42; Path=/",
            },
        )
        m.get(
            STS,
            status=200,
            headers={"Set-Cookie": "serviceToken=TOK; Path=/"},
        )
        # passToken llega en una cookie de la primera respuesta
        with pytest.raises(XiaomiAuthError, match="passToken"):
            await XiaomiAuth(session).login("user", "pw")


async def test_login_captcha_then_success(session) -> None:
    auth = XiaomiAuth(session)
    with aioresponses() as m:
        mock_step1(m)
        m.post(
            AUTH2, body=login_body({"code": 87001, "captchaUrl": "/pass/getCode?icodeType=login"})
        )
        m.get(
            "https://account.xiaomi.com/pass/getCode?icodeType=login",
            body=b"\xff\xd8JPEG",
            headers={"Content-Type": "image/jpeg", "Set-Cookie": "ick=ICK; Path=/"},
        )
        with pytest.raises(XiaomiCaptchaRequired) as err:
            await auth.login("user", "pw")
        assert err.value.image == b"\xff\xd8JPEG"

        mock_step1(m)
        m.post(
            AUTH2,
            body=login_body(
                {"code": 0, "userId": 1, "ssecurity": "AAAA", "passToken": "P", "location": STS}
            ),
        )
        mock_sts(m)
        creds = await auth.submit_captcha("abcd")

        posts = [c for k, v in m.requests.items() if k[0] == "POST" for c in v]
        assert posts[-1].kwargs["data"]["captCode"] == "abcd"
        assert "ick=ICK" in posts[-1].kwargs["headers"]["Cookie"]
    assert creds.service_token == "SERVICE_TOKEN"


async def test_login_two_step_verification_success(session) -> None:
    auth = XiaomiAuth(session)
    notification = "https://account.xiaomi.com/fe/service/identity/authStart?context=CTX"
    with aioresponses() as m:
        mock_step1(m)
        m.post(AUTH2, body=login_body({"code": 0, "notificationUrl": notification}))
        m.get(
            "https://account.xiaomi.com/identity/list?context=CTX",
            body=login_body({"code": 0, "flag": 4}),
            headers={"Set-Cookie": "identity_session=IDS; Path=/"},
        )
        m.get(
            re.compile(r"^https://account\.xiaomi\.com/identity/auth/verifyPhone\?.*$"),
            body=login_body({"code": 0, "maskedPhone": "+34****12"}),
        )
        m.post(
            "https://account.xiaomi.com/identity/auth/sendPhoneTicket",
            body=login_body({"code": 0}),
        )
        with pytest.raises(XiaomiVerificationRequired) as err:
            await auth.login("user", "pw")
        assert err.value.method == "phone"

        m.post(
            re.compile(r"^https://account\.xiaomi\.com/identity/auth/verifyPhone\?.*$"),
            body=login_body({"code": 0, "location": "https://account.xiaomi.com/check"}),
        )
        m.get(
            "https://account.xiaomi.com/check",
            status=302,
            headers={
                "Location": STS,
                "Extension-Pragma": json.dumps({"ssecurity": "SSEC"}),
                "Set-Cookie": "passToken=PT; Path=/",
            },
        )
        m.get(STS, headers={"Set-Cookie": "userId=77; Path=/"})
        # La primera visita a STS no da serviceToken → se renueva con passToken.
        mock_step1_token = login_body({"code": 0, "ssecurity": "SSEC2", "location": STS + "&2"})
        m.get(SERVICE_LOGIN, body=mock_step1_token)
        m.get(STS + "&2", headers={"Set-Cookie": "serviceToken=ST; Path=/"})
        creds = await auth.submit_verification("123456")

    assert creds.user_id == "77"
    assert creds.pass_token == "PT"
    assert creds.ssecurity == "SSEC2"
    assert creds.service_token == "ST"


async def test_login_with_token(session) -> None:
    with aioresponses() as m:
        m.get(
            SERVICE_LOGIN,
            body=login_body({"code": 0, "ssecurity": "SS", "passToken": "NEWPT", "location": STS}),
        )
        mock_sts(m)
        creds = await XiaomiAuth(session).login_with_token("9", "OLDPT")
    assert creds.user_id == "9"
    assert creds.pass_token == "NEWPT"
    assert creds.service_token == "SERVICE_TOKEN"


async def test_login_with_token_expired(session) -> None:
    with aioresponses() as m:
        m.get(SERVICE_LOGIN, body=login_body({"code": 70016, "qs": "x", "_sign": "y"}))
        with pytest.raises(XiaomiAuthError):
            await XiaomiAuth(session).login_with_token("9", "OLDPT")
