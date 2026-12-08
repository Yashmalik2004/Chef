"""Request authentication, CSRF and role enforcement (FastAPI dependencies)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from agent.errors import ChefError
from app.config import get_app_settings
from app.db import get_db
from app.models import User, UserSession
from app.security import hash_token, tokens_equal

SESSION_COOKIE = "chef_session"
CSRF_HEADER = "x-csrf-token"
_UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
_TOUCH_EVERY = timedelta(minutes=5)


@dataclass
class AuthContext:
    user: User
    session: UserSession


def client_ip(request: Request) -> str:
    # With a reverse proxy, run uvicorn with --proxy-headers --forwarded-allow-ips <proxy ip>
    # so request.client reflects the real client address.
    return request.client.host if request.client else "unknown"


def load_session(db: Session, token: Optional[str]) -> Optional[AuthContext]:
    """Validate a raw session token: exists, not revoked, not expired (idle or absolute), user active."""
    if not token or len(token) > 200:
        return None
    sess = db.scalar(select(UserSession).where(UserSession.token_hash == hash_token(token)))
    if sess is None or sess.revoked_at is not None:
        return None
    now = datetime.now(timezone.utc)
    idle = timedelta(minutes=get_app_settings().session_idle_minutes)
    if sess.expires_at <= now or sess.last_seen_at + idle <= now:
        return None
    user = db.get(User, sess.user_id)
    if user is None or not user.is_active:
        return None
    if now - sess.last_seen_at > _TOUCH_EVERY:
        sess.last_seen_at = now
    return AuthContext(user=user, session=sess)


def _check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") not in get_app_settings().allowed_origins:
        raise ChefError("forbidden_origin", "Request origin not allowed.")


def current_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    ctx = load_session(db, request.cookies.get(SESSION_COOKIE))
    if ctx is None:
        raise ChefError("unauthenticated", "Please sign in.")
    if request.method in _UNSAFE:
        _check_origin(request)
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not tokens_equal(sent, ctx.session.csrf_token):
            raise ChefError("csrf_failed", "Your session security token is missing or stale. Reload the page.")
    return ctx


def current_user(ctx: AuthContext = Depends(current_auth)) -> User:
    return ctx.user


def assert_ready(user: User) -> None:
    """A user who may use the product: password changed if required, email verified if enforced."""
    if user.must_change_password:
        raise ChefError("password_change_required", "Change your initial password before continuing.")
    s = get_app_settings()
    if s.require_email_verification and s.email_enabled and not user.email_verified:
        raise ChefError("email_unverified", "Verify your email address before using Chef.")


def require_ready_user(ctx: AuthContext = Depends(current_auth)) -> User:
    assert_ready(ctx.user)
    return ctx.user


def require_admin(user: User = Depends(require_ready_user)) -> User:
    # Role is read from the database on every request, never from the client.
    if user.role != "admin":
        raise ChefError("forbidden", "Administrator access required.")
    return user


def require_public_origin(request: Request) -> None:
    """For unauthenticated state-changing endpoints (login/register): Origin must be ours if present."""
    _check_origin(request)
