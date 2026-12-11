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
