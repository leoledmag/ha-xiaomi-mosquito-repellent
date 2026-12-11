"""Cloud request signing."""

import base64
import hashlib

from wx08zm.cloud import (
    _rc4_drop1024,
    api_base,
    decrypt_rc4,
    enc_signature,
    encrypt_rc4,
    generate_enc_params,
    signed_nonce,
)
from wx08zm.crypto import rc4

SSECURITY = base64.b64encode(b"0123456789abcdef").decode()
NONCE = base64.b64encode(b"\x01" * 12).decode()


def test_rc4_drop():
    key = b"k" * 32
    data = b"hello world"
    assert _rc4_drop1024(key, data) == rc4(key, data, drop=1024)


def test_roundtrip():
    snonce = signed_nonce(SSECURITY, NONCE)
    expected = base64.b64encode(
        hashlib.sha256(base64.b64decode(SSECURITY) + base64.b64decode(NONCE)).digest()
    ).decode()
    assert snonce == expected
    enc = encrypt_rc4(snonce, '{"a":1}')
    assert decrypt_rc4(snonce, enc) == b'{"a":1}'


def test_signature_path():
    url = "https://de.api.io.mi.com/app/home/device_list"
    sig = enc_signature(url, "POST", "SN", {"data": "{}"})
    raw = "POST&/home/device_list&data={}&SN"
    assert sig == base64.b64encode(hashlib.sha1(raw.encode()).digest()).decode()


def test_enc_params_keys():
    snonce = signed_nonce(SSECURITY, NONCE)
    params = generate_enc_params(
        api_base("de") + "/home/device_list", "POST", snonce, NONCE, {"data": "{}"}, SSECURITY
    )
    assert set(params) == {"data", "rc4_hash__", "signature", "ssecurity", "_nonce"}
    assert decrypt_rc4(snonce, params["data"]) == b"{}"


def test_api_base():
    assert api_base("cn") == "https://api.io.mi.com/app"
    assert api_base("de") == "https://de.api.io.mi.com/app"


# ---------------------------------------------------------------- session renewal
import json  # noqa: E402
import re  # noqa: E402
from unittest.mock import patch  # noqa: E402

import aiohttp  # noqa: E402
import pytest  # noqa: E402
from aioresponses import aioresponses  # noqa: E402

from wx08zm.auth import XiaomiCredentials  # noqa: E402
from wx08zm.cloud import XiaomiCloud  # noqa: E402
from wx08zm.exceptions import XiaomiCloudAuthError  # noqa: E402

API = "https://de.api.io.mi.com/app/v2/device/blt_get_beaconkey"
SERVICE_LOGIN = re.compile(r"^https://account\.xiaomi\.com/pass/serviceLogin\?.*$")
STS = "https://sts.api.io.mi.com/sts?d=new"


def _creds(token: str = "OLD") -> XiaomiCredentials:
    return XiaomiCredentials(
        user_id="123", pass_token="PASS", ssecurity=SSECURITY, service_token=token
    )


def _encrypted(result: dict) -> str:
    return encrypt_rc4(signed_nonce(SSECURITY, NONCE), json.dumps({"code": 0, "result": result}))


@pytest.mark.asyncio
async def test_request_renews_expired_session():
    saved = []
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        cloud = XiaomiCloud(session, _creds(), "de", on_credentials_updated=saved.append)
        with aioresponses() as m, patch("wx08zm.cloud.generate_nonce", return_value=NONCE):
            m.post(API, status=401)
            m.get(
                SERVICE_LOGIN,
                body="&&&START&&&"
                + json.dumps(
                    {"code": 0, "ssecurity": SSECURITY, "passToken": "PASS2", "location": STS}
                ),
            )
            m.get(STS, status=200, headers={"Set-Cookie": "serviceToken=NEW; Path=/"}, body="ok")
            m.post(API, status=200, body=_encrypted({"beaconkey": "aabbcc"}))
            assert await cloud.get_beaconkey("blt.1") == "aabbcc"
    assert cloud.credentials.service_token == "NEW"
    assert saved and saved[0].pass_token == "PASS2"


@pytest.mark.asyncio
async def test_request_reauth_needed_when_pass_token_expired():
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        cloud = XiaomiCloud(session, _creds(), "de")
        with aioresponses() as m, patch("wx08zm.cloud.generate_nonce", return_value=NONCE):
            m.post(API, status=401)
            m.get(SERVICE_LOGIN, body="&&&START&&&" + json.dumps({"code": 70016}))
            with pytest.raises(XiaomiCloudAuthError):
                await cloud.get_beaconkey("blt.1")
