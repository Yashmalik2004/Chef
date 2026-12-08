"""OpenAI credential resolution and per-user API key management.

``resolve_credential`` is the ONLY function that decides which OpenAI key a
request may use. It looks solely at the authenticated user's role as stored in
the database:

    admin → platform key (OPENAI_API)
    user  → that user's own key, decrypted from user_api_credentials

No request parameter can influence the choice, and the platform key is never
returned to clients.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Optional

import openai
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from agent.config import get_settings
from agent.errors import ChefError, to_chef_error
from agent.llm import Credential, platform_credential
from app.models import User, UserApiCredential
from app.security import decrypt_secret, encrypt_secret, key_hint

log = logging.getLogger("chef.credentials")

_KEY_RE = re.compile(r"^sk-[A-Za-z0-9_\-]{16,250}$")


def _user_credential_row(db: Session, user: User) -> Optional[UserApiCredential]:
    return db.scalar(select(UserApiCredential).where(UserApiCredential.user_id == user.id))


def resolve_credential(db: Session, user: User) -> Credential:
    if not user.is_active:
        raise ChefError("account_disabled", "This account is disabled.")
    if user.role == "admin":
        return platform_credential()
    row = _user_credential_row(db, user)
    if row is None:
        raise ChefError("api_key_required", "Add your OpenAI API key in Settings → API key before running Chef.")
    if row.key_status == "invalid":
        raise ChefError("api_key_invalid", "Your saved OpenAI API key was rejected by OpenAI. Update it in Settings → API key.")
    return Credential(api_key=SecretStr(decrypt_secret(row.encrypted_api_key, user.id)), source="user")


def key_status_view(db: Session, user: User) -> dict:
    """Safe summary for the UI. Never includes the key itself."""
    if user.role == "admin":
        return {"mode": "platform", "configured": get_settings().openai_configured, "status": "platform",
                "hint": None, "last_validated_at": None}
    row = _user_credential_row(db, user)
    if row is None:
        return {"mode": "personal", "configured": False, "status": None, "hint": None, "last_validated_at": None}
    return {"mode": "personal", "configured": True, "status": row.key_status, "hint": row.key_hint,
            "last_validated_at": row.last_validated_at.isoformat() if row.last_validated_at else None}


def _check_key_with_openai(api_key: str) -> str:
    """Make a safe, free request (list models). Returns 'valid' / 'invalid' / 'unverified'."""
    client = openai.OpenAI(api_key=api_key, timeout=15, max_retries=1)
    try:
        client.models.list()
        return "valid"
    except (openai.AuthenticationError, openai.PermissionDeniedError):
        return "invalid"
    except Exception as exc:  # network / 5xx / rate limit: we can't tell yet
        log.info("Key validation inconclusive: %s", to_chef_error(exc).code)
        return "unverified"


def save_user_key(db: Session, user: User, raw_key: str) -> dict:
    if user.role == "admin":
        raise ChefError("not_applicable", "Admin accounts use the platform key; no personal key is needed.")
    api_key = (raw_key or "").strip()
    if not _KEY_RE.match(api_key):
        raise ChefError("invalid_key_format", "That doesn't look like an OpenAI API key (it should start with “sk-”).")
    status = _check_key_with_openai(api_key)
    if status == "invalid":
        raise ChefError("api_key_rejected", "OpenAI rejected this key. Check that it is active and copied completely.")
    blob, version = encrypt_secret(api_key, user.id)
    row = _user_credential_row(db, user)
    now = datetime.now(timezone.utc)
    if row is None:
        row = UserApiCredential(user_id=user.id, encrypted_api_key=blob, key_version=version,
                                key_hint=key_hint(api_key), key_status=status)
        db.add(row)
    else:
        row.encrypted_api_key, row.key_version, row.key_hint, row.key_status = blob, version, key_hint(api_key), status
    row.last_validated_at = now if status == "valid" else None
    db.flush()
    return key_status_view(db, user)


def revalidate_user_key(db: Session, user: User) -> dict:
    row = _user_credential_row(db, user)
    if row is None:
        raise ChefError("api_key_required", "No API key is saved.")
    status = _check_key_with_openai(decrypt_secret(row.encrypted_api_key, user.id))
    row.key_status = status
    if status == "valid":
        row.last_validated_at = datetime.now(timezone.utc)
    db.flush()
    return key_status_view(db, user)


def mark_key_invalid(db: Session, user_id) -> None:
    """Called when OpenAI rejects a user's key during a run."""
    row = db.scalar(select(UserApiCredential).where(UserApiCredential.user_id == user_id))
    if row is not None:
        row.key_status = "invalid"


def delete_user_key(db: Session, user: User) -> None:
    row = _user_credential_row(db, user)
    if row is not None:
        db.delete(row)
        db.flush()  # autoflush is off; make the deletion visible to the status read that follows
