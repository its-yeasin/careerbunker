"""Password hashing (scrypt), HS256 JWT access tokens and opaque tokens.

Implemented with the Python standard library so the security core has no
third-party dependencies.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any, Dict, Optional

from app.core.config import settings

# scrypt parameters (N=2^15, r=8, p=1 ≈ 32 MiB, ~60-100ms) — OWASP-recommended range.
_SCRYPT_N = 2**15
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 64
_SCRYPT_MAXMEM = 128 * 1024 * 1024

JWT_ISSUER = "careerbunker"


class TokenError(Exception):
    pass


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


# ── Passwords ────────────────────────────────────────────────────────────────
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_SCRYPT_DKLEN, maxmem=_SCRYPT_MAXMEM
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algo, n, r, p, salt_b64, dk_b64 = encoded.split("$")
        if algo != "scrypt":
            return False
        expected = _b64d(dk_b64)
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=_b64d(salt_b64),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
            maxmem=_SCRYPT_MAXMEM,
        )
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


def validate_password_strength(password: str) -> Optional[str]:
    if len(password) < 10:
        return "Password must be at least 10 characters long."
    if len(password) > 256:
        return "Password is too long."
    classes = sum(
        [
            any(c.islower() for c in password),
            any(c.isupper() for c in password),
            any(c.isdigit() for c in password),
            any(not c.isalnum() for c in password),
        ]
    )
    if classes < 3:
        return "Use at least three of: lowercase letters, uppercase letters, digits, symbols."
    return None


# ── JWT (HS256) ──────────────────────────────────────────────────────────────
def _sign(signing_input: bytes) -> str:
    return _b64e(hmac.new(settings.secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest())


def encode_jwt(payload: Dict[str, Any]) -> str:
    header = {"alg": "HS256", "typ": "JWT"}
    segments = [_b64e(json.dumps(header, separators=(",", ":")).encode()), _b64e(json.dumps(payload, separators=(",", ":")).encode())]
    signing_input = ".".join(segments).encode("ascii")
    return ".".join(segments + [_sign(signing_input)])


def decode_jwt(token: str) -> Dict[str, Any]:
    try:
        header_b64, payload_b64, sig = token.split(".")
    except ValueError as exc:
        raise TokenError("malformed token") from exc
    try:
        header = json.loads(_b64d(header_b64))
    except Exception as exc:
        raise TokenError("malformed header") from exc
    if header.get("alg") != "HS256":
        raise TokenError("unsupported algorithm")
    expected = _sign(f"{header_b64}.{payload_b64}".encode("ascii"))
    if not hmac.compare_digest(expected, sig):
        raise TokenError("bad signature")
    try:
        payload = json.loads(_b64d(payload_b64))
    except Exception as exc:
        raise TokenError("malformed payload") from exc
    if payload.get("iss") != JWT_ISSUER:
        raise TokenError("bad issuer")
    if int(payload.get("exp", 0)) < int(time.time()):
        raise TokenError("token expired")
    return payload


def create_access_token(user_id: str, role: str, token_version: int, session_id: Optional[str] = None) -> str:
    now = int(time.time())
    payload = {
        "sub": user_id,
        "role": role,
        "tv": token_version,
        "sid": session_id,
        "iat": now,
        "exp": now + settings.access_token_ttl_minutes * 60,
        "iss": JWT_ISSUER,
        "typ": "access",
    }
    return encode_jwt(payload)


def decode_access_token(token: str) -> Dict[str, Any]:
    payload = decode_jwt(token)
    if payload.get("typ") != "access":
        raise TokenError("wrong token type")
    return payload


# ── Opaque tokens ────────────────────────────────────────────────────────────
def generate_opaque_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
