"""Audit trail. Never pass passwords, API keys, tokens or prompts in ``details``."""

from __future__ import annotations

import logging
import uuid
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.models import AuditEvent

log = logging.getLogger("chef.audit")

_FORBIDDEN_KEYS = {"password", "api_key", "token", "secret", "prompt", "authorization", "cookie"}


def audit(
    db: Session,
    event_type: str,
    *,
    actor_id: Optional[uuid.UUID] = None,
    target_id: Optional[uuid.UUID] = None,
    ip: Optional[str] = None,
    severity: str = "info",
    **details: Any,
) -> None:
    safe = {k: v for k, v in details.items() if not any(f in k.lower() for f in _FORBIDDEN_KEYS)}
    db.add(AuditEvent(event_type=event_type, actor_user_id=actor_id, target_user_id=target_id,
                      ip=(ip or None) and ip[:64], severity=severity, details=safe))
    log.info("audit %s actor=%s target=%s", event_type, actor_id, target_id)
