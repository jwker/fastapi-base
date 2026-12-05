"""WP2 凭证加密测试：AES-256-GCM、独立 nonce、存储格式、篡改检测与掩码。"""

import base64
import json

import pytest

from app.core.config import settings
from app.core.gateway_crypto import (
    GatewayCryptoError,
    decrypt_secret,
    encrypt_secret,
    mask_secret,
)


@pytest.fixture(autouse=True)
def configured_gateway_key(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "unit-test-gateway-key-0123456789")


def test_encrypt_decrypt_roundtrip():
    plaintext = "sk-upstream-凭证-1234567890"
    token = encrypt_secret(plaintext)
    assert token != plaintext
    assert decrypt_secret(token) == plaintext


def test_each_encryption_uses_a_fresh_nonce():
    plaintext = "same-secret-value"
    first, second = encrypt_secret(plaintext), encrypt_secret(plaintext)
    assert first != second

    first_payload = json.loads(first)
    second_payload = json.loads(second)
    assert first_payload["nonce"] != second_payload["nonce"]


def test_ciphertext_format_contains_base64_parts():
    token = encrypt_secret("secret")
    payload = json.loads(token)
    assert set(payload) == {"v", "nonce", "ciphertext", "tag"}
    assert payload["v"] == 1

    nonce = base64.b64decode(payload["nonce"], validate=True)
    ciphertext = base64.b64decode(payload["ciphertext"], validate=True)
    tag = base64.b64decode(payload["tag"], validate=True)
    assert len(nonce) == 12
    assert len(tag) == 16
    assert len(ciphertext) == len("secret")


def test_tampered_ciphertext_is_rejected():
    payload = json.loads(encrypt_secret("secret"))
    data = bytearray(base64.b64decode(payload["ciphertext"]))
    data[0] ^= 0x01
    payload["ciphertext"] = base64.b64encode(bytes(data)).decode()
    with pytest.raises(GatewayCryptoError):
        decrypt_secret(json.dumps(payload))


def test_tampered_tag_is_rejected():
    payload = json.loads(encrypt_secret("secret"))
    tag = bytearray(base64.b64decode(payload["tag"]))
    tag[0] ^= 0x01
    payload["tag"] = base64.b64encode(bytes(tag)).decode()
    with pytest.raises(GatewayCryptoError):
        decrypt_secret(json.dumps(payload))


def test_different_key_cannot_decrypt(monkeypatch):
    token = encrypt_secret("secret")
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "another-gateway-key-9876543210")
    with pytest.raises(GatewayCryptoError):
        decrypt_secret(token)


def test_missing_key_rejects_encryption(monkeypatch):
    monkeypatch.setattr(settings, "GATEWAY_ENCRYPTION_KEY", "")
    with pytest.raises(GatewayCryptoError):
        encrypt_secret("secret")


def test_invalid_ciphertext_is_rejected():
    with pytest.raises(GatewayCryptoError):
        decrypt_secret("not-a-valid-ciphertext")


def test_mask_secret():
    assert mask_secret("sk-1234567890") == "••••7890"
    assert mask_secret("abcd") == "••••abcd"
    assert mask_secret("") == ""
