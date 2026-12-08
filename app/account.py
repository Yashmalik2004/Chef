"""Account settings: profile, password, personal API key, usage, deletion."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from agent.errors import ChefError
from agent.workspace import Workspace
from app.audit import audit
from app.auth import clear_session_cookie, user_public
from app.credentials import delete_user_key, key_status_view, revalidate_user_key, save_user_key
from app.db import get_db
from app.deps import AuthContext, client_ip, current_auth, current_user
from app.models import Project, Run, UsageRecord, User, UserSession
from app.ratelimit import enforce
from app.security import hash_password, password_problems, verify_password

log = logging.getLogger("chef.account")
router = APIRouter(prefix="/api/account", tags=["account"])


class ProfileBody(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)

    @field_validator("full_name")
    @classmethod
    def _clean(cls, v: str) -> str:
        v = " ".join(v.split())
        if len(v) < 2 or any(c in v for c in "<>{}"):
            raise ValueError("Enter your full name.")
        return v


class PasswordBody(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=1, max_length=128)
    confirm_password: str = Field(..., min_length=1, max_length=128)


class ApiKeyBody(BaseModel):
    api_key: str = Field(..., min_length=10, max_length=300)


class DeleteBody(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


@router.patch("/profile")
def update_profile(body: ProfileBody, user: User = Depends(current_user)):
    user.full_name = body.full_name
    return {"user": user_public(user)}


@router.post("/password")
def change_password(body: PasswordBody, request: Request, ctx: AuthContext = Depends(current_auth), db: Session = Depends(get_db)):
    user = ctx.user
    enforce("password", f"user:{user.id}")
    if not verify_password(user.password_hash, body.current_password):
        audit(db, "auth.password_change_failed", actor_id=user.id, target_id=user.id, ip=client_ip(request), severity="warning")
        db.commit()
        raise ChefError("invalid_credentials", "Your current password is incorrect.")
    if body.new_password != body.confirm_password:
        raise ChefError("validation_error", "The new passwords don't match.")
    if body.new_password == body.current_password:
        raise ChefError("validation_error", "Choose a password different from the current one.")
    problems = password_problems(body.new_password, user.email, user.full_name)
    if problems:
        raise ChefError("weak_password", " ".join(problems))
    user.password_hash = hash_password(body.new_password)
    user.must_change_password = False
    # Sign out every other session.
    db.execute(update(UserSession)
               .where(UserSession.user_id == user.id, UserSession.id != ctx.session.id, UserSession.revoked_at.is_(None))
               .values(revoked_at=datetime.now(timezone.utc)))
    audit(db, "auth.password_changed", actor_id=user.id, target_id=user.id, ip=client_ip(request))
    return {"user": user_public(user)}


# ── personal OpenAI key ──────────────────────────────────────────────────────
@router.get("/api-key")
def get_api_key(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return key_status_view(db, user)


@router.put("/api-key")
def put_api_key(body: ApiKeyBody, request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    enforce("api_key", f"user:{user.id}")
    view = save_user_key(db, user, body.api_key)
    audit(db, "credential.saved", actor_id=user.id, target_id=user.id, ip=client_ip(request), status=view["status"])
    return view


@router.post("/api-key/validate")
def validate_api_key(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    enforce("api_key", f"user:{user.id}")
    view = revalidate_user_key(db, user)
    audit(db, "credential.validated", actor_id=user.id, target_id=user.id, ip=client_ip(request), status=view["status"])
    return view


@router.delete("/api-key")
def remove_api_key(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    delete_user_key(db, user)
    audit(db, "credential.removed", actor_id=user.id, target_id=user.id, ip=client_ip(request))
    return key_status_view(db, user)


# ── usage ────────────────────────────────────────────────────────────────────
@router.get("/usage")
def my_usage(user: User = Depends(current_user), db: Session = Depends(get_db)):
    since = datetime.now(timezone.utc) - timedelta(days=30)
    totals = db.execute(
        select(func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0),
               func.sum(UsageRecord.estimated_cost), func.count(UsageRecord.estimated_cost), func.count())
        .where(UsageRecord.user_id == user.id, UsageRecord.created_at >= since)
    ).one()
    runs = db.execute(
        select(Run.status, func.count()).where(Run.user_id == user.id, Run.started_at >= since).group_by(Run.status)
    ).all()
    projects = db.scalar(select(func.count()).select_from(Project).where(Project.user_id == user.id))
    return {
        "window_days": 30,
        "input_tokens": int(totals[0]),
        "output_tokens": int(totals[1]),
        # Only an estimate, and only when every record had a configured price.
        "estimated_cost": float(totals[2]) if totals[2] is not None and totals[3] == totals[4] and totals[4] else None,
        "runs": {status: count for status, count in runs},
        "projects": projects,
    }


# ── delete account ───────────────────────────────────────────────────────────
@router.post("/delete")
def delete_account(body: DeleteBody, request: Request, response: Response,
                   ctx: AuthContext = Depends(current_auth), db: Session = Depends(get_db)):
    user = ctx.user
    if not verify_password(user.password_hash, body.password):
        raise ChefError("invalid_credentials", "Your password is incorrect.")
    if user.role == "admin":
        admins = db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True)))
        if admins <= 1:
            raise ChefError("last_admin", "You are the only administrator; the account can't be deleted.")
    storage = [p for p in db.scalars(select(Project.storage_path).where(Project.user_id == user.id))]
    audit(db, "user.deleted_self", target_id=None, ip=client_ip(request), deleted_user=str(user.id))
    db.delete(user)  # cascades to sessions, credentials, projects, runs, usage
    db.flush()
    for path in storage:
        try:
            Workspace(path).delete()
        except Exception:
            log.warning("Could not remove workspace for deleted user", exc_info=True)
    clear_session_cookie(response)
    return {"deleted": True}
