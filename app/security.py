"""Cryptographic primitives: password hashing, tokens, and secret encryption."""

from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import struct
import uuid

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from agent.errors import ChefError
from app.config import get_app_settings

# Argon2id with OWASP-recommended parameters (m=19 MiB, t=2, p=1) or stronger.
_hasher = PasswordHasher(time_cost=3, memory_cost=19 * 1024, parallelism=1, hash_len=32, salt_len=16)
# Verified against when the account does not exist, so response time doesn't reveal registration.
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


_COMMON = {
    "password", "password1", "password123", "123456789", "1234567890", "qwerty123", "qwertyuiop",
    "letmein123", "welcome123", "iloveyou12", "admin12345", "passw0rd123", "11111111111", "abc123456789",
}


def password_problems(password: str, email: str = "", full_name: str = "") -> list[str]:
    """Return human-readable reasons a password is too weak (empty list = acceptable)."""
    problems = []
    if len(password) < 8:
        problems.append("Use at least 8 characters.")
    if len(password) > 128:
        problems.append("Use at most 128 characters.")
    classes = sum(bool(re.search(p, password)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if len(password) < 16 and classes < 3:
        problems.append("Mix at least three of: lowercase, uppercase, numbers, symbols (or use 16+ characters).")
    lowered = password.lower()
    if lowered in _COMMON or len(set(password)) < 4:
        problems.append("This password is too common or repetitive.")
    # Passwords may contain the user's name or email (product decision, 2026-12-08).
    return problems


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def hash_token(token: str) -> str:
    """Session / verification tokens are stored only as SHA-256 digests."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def tokens_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


# ── Secret encryption (AES-256-GCM) ──────────────────────────────────────────
# Layout: 4-byte key version | 12-byte nonce | ciphertext+tag.
# The owning user id is bound as associated data, so a ciphertext copied to
# another user's row fails authentication instead of decrypting.

def encrypt_secret(plaintext: str, user_id: uuid.UUID) -> tuple[bytes, int]:
    settings = get_app_settings()
    key = settings.encryption_keys.get(settings.active_key_version)
    if not key:
        raise ChefError("encryption_unavailable",
                        "Server encryption is not configured (CHEF_ENCRYPTION_KEY). Contact the administrator.")
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), user_id.bytes)
    return struct.pack(">I", settings.active_key_version) + nonce + ct, settings.active_key_version


def decrypt_secret(blob: bytes, user_id: uuid.UUID) -> str:
    if len(blob) < 4 + 12 + 16:
        raise ChefError("credential_corrupt", "The stored API key could not be read. Please save it again.")
    version = struct.unpack(">I", blob[:4])[0]
    key = get_app_settings().encryption_keys.get(version)
    if not key:
        raise ChefError("credential_corrupt", "The stored API key could not be read. Please save it again.")
    try:
        return AESGCM(key).decrypt(blob[4:16], blob[16:], user_id.bytes).decode("utf-8")
    except InvalidTag:
        raise ChefError("credential_corrupt", "The stored API key could not be read. Please save it again.") from None


def key_hint(api_key: str) -> str:
    return f"…{api_key[-4:]}" if len(api_key) >= 8 else "…"
