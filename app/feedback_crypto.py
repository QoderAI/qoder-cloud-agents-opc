"""Feedback relay 公钥信封：标准库实现 RSA-OAEP-SHA256 分块加密（ADR-145）。

只实现客户端公钥加密；私钥永远只在 GitHub Actions secret，由 openssl 解密。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from typing import Any


def _b64u_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _b64u_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _mgf1(seed: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        out.extend(hashlib.sha256(seed + counter.to_bytes(4, "big")).digest())
        counter += 1
    return bytes(out[:length])


def _oaep_encrypt(chunk: bytes, n: int, e: int, size: int) -> bytes:
    hlen = hashlib.sha256().digest_size
    if len(chunk) > size - 2 * hlen - 2:
        raise ValueError("RSA-OAEP chunk too large")
    data_block = hashlib.sha256(b"").digest() + b"\0" * (size - len(chunk) - 2 * hlen - 2) + b"\1" + chunk
    seed = os.urandom(hlen)
    db_mask = _mgf1(seed, size - hlen - 1)
    masked_db = bytes(a ^ b for a, b in zip(data_block, db_mask))
    seed_mask = _mgf1(masked_db, hlen)
    masked_seed = bytes(a ^ b for a, b in zip(seed, seed_mask))
    encoded = b"\0" + masked_seed + masked_db
    encrypted = pow(int.from_bytes(encoded, "big"), e, n)
    return encrypted.to_bytes(size, "big")


def seal_json(payload: dict[str, Any], public_jwk: dict[str, str]) -> str:
    """返回可直接作为 public issue body 的版本化密文信封。"""
    if public_jwk.get("kty") != "RSA" or not public_jwk.get("n") or not public_jwk.get("e"):
        raise ValueError("invalid relay RSA public key")
    n = int.from_bytes(_b64u_decode(public_jwk["n"]), "big")
    e = int.from_bytes(_b64u_decode(public_jwk["e"]), "big")
    size = (n.bit_length() + 7) // 8
    chunk_size = size - 2 * hashlib.sha256().digest_size - 2
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    chunks = [_b64u_encode(_oaep_encrypt(raw[i:i + chunk_size], n, e, size))
              for i in range(0, len(raw), chunk_size)]
    return json.dumps({
        "version": 1,
        "algorithm": "RSA-OAEP-256-chunked",
        "key_id": public_jwk.get("kid", "relay-v1"),
        "chunks": chunks,
    }, separators=(",", ":"))
