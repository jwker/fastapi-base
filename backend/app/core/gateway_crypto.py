"""网关凭证加密：AES-256-GCM，每个值使用独立 nonce。

存储格式是一段 JSON 文本，包含版本号、nonce、密文和认证标签，
三部分均为 base64。加密密钥从环境变量 GATEWAY_ENCRYPTION_KEY 派生，
派生前使用 SHA-256，保证任意长度的配置串都能得到 32 字节密钥。
"""

import base64
import binascii
import hashlib
import json
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from loguru import logger

from app.core.config import settings

NONCE_BYTES = 12
TAG_BYTES = 16
CIPHERTEXT_VERSION = 1


class GatewayCryptoError(Exception):
    """凭证加密或解密失败。异常消息不包含明文或密钥。"""


def _derive_key() -> bytes:
    key_text = (settings.GATEWAY_ENCRYPTION_KEY or "").strip()
    if not key_text:
        raise GatewayCryptoError("GATEWAY_ENCRYPTION_KEY 未配置")
    return hashlib.sha256(key_text.encode("utf-8")).digest()


def encrypt_secret(plaintext: str) -> str:
    """加密凭证，返回可直接存入 Text 字段的 JSON 文本。"""
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(_derive_key()).encrypt(nonce, plaintext.encode("utf-8"), None)
    ciphertext, tag = sealed[:-TAG_BYTES], sealed[-TAG_BYTES:]
    payload = {
        "v": CIPHERTEXT_VERSION,
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
        "tag": base64.b64encode(tag).decode("ascii"),
    }
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=True)


def decrypt_secret(token: str) -> str:
    """解密 encrypt_secret 生成的文本；篡改、换钥或格式错误都会失败。"""
    try:
        payload = json.loads(token)
        if payload.get("v") != CIPHERTEXT_VERSION:
            raise ValueError("unsupported ciphertext version")
        nonce = base64.b64decode(payload["nonce"], validate=True)
        ciphertext = base64.b64decode(payload["ciphertext"], validate=True)
        tag = base64.b64decode(payload["tag"], validate=True)
        if len(nonce) != NONCE_BYTES or len(tag) != TAG_BYTES:
            raise ValueError("invalid nonce or tag length")
        plaintext = AESGCM(_derive_key()).decrypt(nonce, ciphertext + tag, None)
        return plaintext.decode("utf-8")
    except (InvalidTag, KeyError, TypeError, ValueError, binascii.Error, UnicodeDecodeError) as exc:
        logger.warning("凭证解密失败，可能是密文被篡改或加密密钥变更")
        raise GatewayCryptoError("凭证解密失败") from exc


def mask_secret(plaintext: str) -> str:
    """生成凭证提示：只显示末四位。"""
    if not plaintext:
        return ""
    return "••••" + plaintext[-4:]
