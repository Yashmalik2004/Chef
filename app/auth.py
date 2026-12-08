"""Registration, login, logout, session info and email verification."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, or_, select
from sqlalchemy.orm import Session

from agent.errors import ChefError
from app.audit import audit
from app.config import get_app_settings
from app.credentials import key_status_view
from app.db import get_db
from app.deps import SESSION_COOKIE, AuthContext, client_ip, current_auth, require_public_origin
from app.emailer import issue_verification
from app.models import EmailVerificationToken, PlatformSetting, User, UserSession
from app.ratelimit import enforce
from app.security import hash_password, hash_token, needs_rehash, new_token, password_problems, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


# ── helpers ──────────────────────────────────────────────────────────────────
def normalise_email(email: str) -> str:
    return email.strip().lower()


def user_public(user: User) -> dict:
    return {
        "id": str(user.id),
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "is_active": user.is_active,
        "email_verified": user.email_verified,
        "must_change_password": user.must_change_password,
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
    }


def registration_open(db: Session) -> bool:
    row = db.get(PlatformSetting, "registration_open")
    return True if row is None else bool(row.value)


def start_session(db: Session, response: Response, request: Request, user: User) -> UserSession:
    s = get_app_settings()
    now = datetime.now(timezone.utc)
    # Housekeeping: drop this user's dead sessions.
    db.execute(delete(UserSession).where(
        UserSession.user_id == user.id,
        or_(UserSession.expires_at < now, UserSession.revoked_at.is_not(None)),
    ))
    token = new_token()
    sess = UserSession(
        user_id=user.id, token_hash=hash_token(token), csrf_token=new_token(24),
        expires_at=now + timedelta(days=s.session_max_days), last_seen_at=now,
        ip=client_ip(request)[:64], user_agent=(request.headers.get("user-agent") or "")[:300],
    )
    db.add(sess)
    db.flush()
    response.set_cookie(
        SESSION_COOKIE, token, max_age=s.session_max_days * 86400, httponly=True,
        secure=s.cookie_secure, samesite="lax", path="/",
    )
    return sess


def clear_session_cookie(response: Response) -> None:
    s = get_app_settings()
    response.delete_cookie(SESSION_COOKIE, path="/", secure=s.cookie_secure, httponly=True, samesite="lax")


def me_payload(db: Session, ctx_user: User, sess: UserSession) -> dict:
    s = get_app_settings()
    return {
        "user": user_public(ctx_user),
        "csrf_token": sess.csrf_token,
        "api_key": key_status_view(db, ctx_user),
        "email_verification": {
            "available": s.email_enabled,
            "required": s.require_email_verification and s.email_enabled,
        },
    }


# ── schemas ──────────────────────────────────────────────────────────────────
class RegisterBody(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)

    @field_validator("full_name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2 or any(c in v for c in "<>{}"):
            raise ValueError("Enter your full name.")
        return v


class LoginBody(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class VerifyBody(BaseModel):
    token: str = Field(..., min_length=10, max_length=200)


# ── routes ───────────────────────────────────────────────────────────────────
@router.post("/register", status_code=201, dependencies=[Depends(require_public_origin)])
def register(body: RegisterBody, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    enforce("register", ip)
    if not registration_open(db):
        raise ChefError("registration_closed", "New registrations are currently closed.")
    email = normalise_email(str(body.email))
    if body.password != body.confirm_password:
        raise ChefError("validation_error", "The passwords don't match.")
    problems = password_problems(body.password, email, body.full_name)
    if problems:
        raise ChefError("weak_password", " ".join(problems))
    if db.scalar(select(func.count()).select_from(User).where(User.email == email)):
        raise ChefError("email_taken", "An account with this email already exists. Sign in instead.")

    # Public sign-up always creates a normal user; the role is not client-controllable.
    user = User(full_name=body.full_name, email=email, password_hash=hash_password(body.password), role="user")
    db.add(user)
    db.flush()
    sent = issue_verification(db, user)
    sess = start_session(db, response, request, user)
    user.last_login_at = datetime.now(timezone.utc)
    audit(db, "user.registered", actor_id=user.id, target_id=user.id, ip=ip, verification_email_sent=sent)
    return {**me_payload(db, user, sess), "verification_email_sent": sent}


@router.post("/login", dependencies=[Depends(require_public_origin)])
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = client_ip(request)
    enforce("login", ip)
    s = get_app_settings()
    email = normalise_email(str(body.email))
    user = db.scalar(select(User).where(User.email == email))
    now = datetime.now(timezone.utc)

    if user is not None and user.locked_until and user.locked_until > now:
        verify_password(None, body.password)  # keep timing uniform
        audit(db, "auth.login_blocked", target_id=user.id, ip=ip, severity="warning")
        db.commit()  # keep the audit row; the error response rolls back the request transaction
        raise ChefError("account_locked", "Too many failed sign-in attempts. Try again later.")

    if user is None or not verify_password(user.password_hash, body.password):
        if user is not None:
            user.failed_login_count += 1
            if user.failed_login_count >= s.login_max_failures:
                user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
                user.failed_login_count = 0
                audit(db, "auth.account_locked", target_id=user.id, ip=ip, severity="warning")
        audit(db, "auth.login_failed", target_id=user.id if user else None, ip=ip, severity="warning")
        db.commit()  # persist the counter even though we return an error
        raise ChefError("invalid_credentials", "Incorrect email or password.")

    if not user.is_active:
        audit(db, "auth.login_disabled_account", target_id=user.id, ip=ip, severity="warning")
        db.commit()
        raise ChefError("account_disabled", "This account has been disabled. Contact the administrator.")

    user.failed_login_count = 0
    user.locked_until = None
    user.last_login_at = now
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)
    sess = start_session(db, response, request, user)
    audit(db, "auth.login", actor_id=user.id, target_id=user.id, ip=ip)
    return me_payload(db, user, sess)


@router.post("/logout")
def logout(response: Response, request: Request, ctx: AuthContext = Depends(current_auth), db: Session = Depends(get_db)):
    ctx.session.revoked_at = datetime.now(timezone.utc)
    clear_session_cookie(response)
    audit(db, "auth.logout", actor_id=ctx.user.id, target_id=ctx.user.id, ip=client_ip(request))
    return {"ok": True}


@router.get("/me")
def me(ctx: AuthContext = Depends(current_auth), db: Session = Depends(get_db)):
    return me_payload(db, ctx.user, ctx.session)


@router.post("/verify-email", dependencies=[Depends(require_public_origin)])
def verify_email(body: VerifyBody, request: Request, db: Session = Depends(get_db)):
    enforce("verify", client_ip(request))
    now = datetime.now(timezone.utc)
    row = db.scalar(select(EmailVerificationToken).where(EmailVerificationToken.token_hash == hash_token(body.token)))
    if row is None or row.used_at is not None or row.expires_at <= now:
        raise ChefError("invalid_token", "This verification link is invalid or has expired. Request a new one.")
    row.used_at = now
    user = db.get(User, row.user_id)
    if user is None:
        raise ChefError("invalid_token", "This verification link is invalid or has expired.")
    user.email_verified = True
    audit(db, "user.email_verified", actor_id=user.id, target_id=user.id, ip=client_ip(request))
    return {"ok": True}


@router.post("/resend-verification")
def resend_verification(request: Request, ctx: AuthContext = Depends(current_auth), db: Session = Depends(get_db)):
    enforce("verify", f"user:{ctx.user.id}")
    if ctx.user.email_verified:
        return {"sent": False, "reason": "already_verified"}
    if not get_app_settings().email_enabled:
        return {"sent": False, "reason": "email_not_configured"}
    return {"sent": issue_verification(db, ctx.user)}
