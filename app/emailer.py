"""Transactional email (verification links) over SMTP.

Email is optional: without SMTP settings no messages are sent and accounts
stay unverified. Nothing pretends verification happened.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.config import get_app_settings
from app.models import EmailVerificationToken, User
from app.security import hash_token, new_token

log = logging.getLogger("chef.email")

VERIFY_TTL = timedelta(hours=24)


def send_email(to: str, subject: str, body: str) -> None:
    s = get_app_settings()
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = s.smtp_from, to, subject
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        if s.smtp_starttls:
            smtp.starttls(context=ssl.create_default_context())
        if s.smtp_username:
            smtp.login(s.smtp_username, s.smtp_password)
        smtp.send_message(msg)


def issue_verification(db: Session, user: User) -> bool:
    """Create a verification token and email it. Returns False if email is not configured or sending failed."""
    s = get_app_settings()
    if not s.email_enabled or user.email_verified:
        return False
    # Invalidate previous unused tokens.
    db.execute(update(EmailVerificationToken)
               .where(EmailVerificationToken.user_id == user.id, EmailVerificationToken.used_at.is_(None))
               .values(used_at=datetime.now(timezone.utc)))
    token = new_token()
    db.add(EmailVerificationToken(user_id=user.id, token_hash=hash_token(token),
                                  expires_at=datetime.now(timezone.utc) + VERIFY_TTL))
    db.flush()
    link = f"{s.public_url}/verify-email?token={token}"
    try:
        send_email(user.email, "Verify your Chef account",
                   f"Hi {user.full_name},\n\nConfirm your email address for Chef by opening this link:\n\n{link}\n\n"
                   "The link expires in 24 hours. If you didn't create a Chef account, ignore this message.\n")
        return True
    except (OSError, smtplib.SMTPException) as exc:
        log.warning("Verification email failed: %s", type(exc).__name__)
        return False
