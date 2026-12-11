"""Crypto helpers."""

import os

from Cryptodome.Cipher import AES

from wx08zm.crypto import aes_ccm_ctr_decrypt, int_le, normalize_beaconkey, rc4


def test_rc4_known_vector():
    # RFC 6229 style classic vector: Key="Key", Plaintext="Plaintext"
    assert rc4(b"Key", b"Plaintext").hex() == "bbf316e8d940af0ad3"


def test_rc4_matches_mi_home_native():
    # value produced by emulating libblecipher.so nativeEncrypt (ARM64)
    key = bytes.fromhex("00112233445566778899aabb")
    assert rc4(key, bytes.fromhex("00bc43cd0102030405")).hex() == "36d77e702e9ebc722d"


def test_int_le():
    assert int_le(0xCD43BC00) == bytes.fromhex("00bc43cd")
    assert int_le(0xDE85CA90) == bytes.fromhex("90ca85de")


def test_ccm_ctr_matches_pycryptodome():
    key = os.urandom(16)
    nonce = os.urandom(12)
    plain = os.urandom(23)
    cipher = AES.new(key, AES.MODE_CCM, nonce=nonce, mac_len=4)
    cipher.update(b"\x11")
    enc, _tag = cipher.encrypt_and_digest(plain)
    assert aes_ccm_ctr_decrypt(key, nonce, enc) == plain


def test_normalize_key():
    key = bytes(range(12))
    assert normalize_beaconkey(key) == bytes(range(6)) + bytes.fromhex("8d3d3c97") + bytes(
        range(6, 12)
    )
