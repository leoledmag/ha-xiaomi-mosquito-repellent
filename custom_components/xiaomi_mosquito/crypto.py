"""Small crypto helpers (RC4 and MiBeacon v2/v3 decryption).

Only the standard library and ``cryptography`` (bundled with Home Assistant)
are used, so the integration has no extra requirements.
"""

from __future__ import annotations

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

LEGACY_KEY_FILLER = bytes.fromhex("8d3d3c97")


def rc4(key: bytes, data: bytes, drop: int = 0) -> bytes:
    """RC4 (optionally RC4-drop[n]).

    The Mi Home native ``libblecipher.so`` ``nativeEncrypt`` is plain RC4 with
    the given key (verified by emulating the ARM64 library).
    """
    if not key:
        raise ValueError("RC4 key must not be empty")
    s = list(range(256))
    j = 0
    klen = len(key)
    for i in range(256):
        j = (j + s[i] + key[i % klen]) & 0xFF
        s[i], s[j] = s[j], s[i]
    i = j = 0
    out = bytearray()
    for _ in range(drop):
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
    for byte in data:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(byte ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def int_le(value: int) -> bytes:
    """Return a 32 bit integer as 4 little endian bytes (z63.OooOOOO in the APK)."""
    return (value & 0xFFFFFFFF).to_bytes(4, "little")


def normalize_beaconkey(key: bytes) -> bytes:
    """Return a 16 byte AES key from a 12 byte (legacy) or 16 byte beacon key."""
    if len(key) == 12:
        return key[0:6] + LEGACY_KEY_FILLER + key[6:]
    if len(key) == 16:
        return key
    raise ValueError("Beacon key must be 12 or 16 bytes (24 or 32 hex characters)")


def aes_ccm_ctr_decrypt(key: bytes, nonce: bytes, ciphertext: bytes) -> bytes:
    """Decrypt the CTR part of AES-CCM without verifying the tag.

    MiBeacon v2/v3 only transmits a truncated tag that is not reliable, so we
    decrypt the payload (counter blocks A_1, A_2, ...) and validate it by
    structure instead.
    """
    if len(nonce) > 13 or len(nonce) < 7:
        raise ValueError("Invalid CCM nonce length")
    q = 15 - len(nonce)
    counter0 = bytes([q - 1]) + nonce + (1).to_bytes(q, "big")
    decryptor = Cipher(algorithms.AES(key), modes.CTR(counter0)).decryptor()
    return decryptor.update(ciphertext) + decryptor.finalize()


def aes_ccm_ctr_encrypt(key: bytes, nonce: bytes, plaintext: bytes) -> bytes:
    """Inverse of :func:`aes_ccm_ctr_decrypt` (CTR is symmetric)."""
    return aes_ccm_ctr_decrypt(key, nonce, plaintext)
