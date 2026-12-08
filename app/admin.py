"""Administrator API: platform metrics, analytics, user management, activity, settings.

All figures are computed from PostgreSQL at request time. Time buckets are UTC.
Every route depends on ``require_admin``, which re-reads the role from the
database on each request.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import Date, case, cast, func, or_, select, update
from sqlalchemy.orm import Session

from agent.config import get_settings
from agent.errors import ChefError
from app.audit import audit
from app.auth import user_public
from app.config import get_app_settings
from app.db import get_db
from app.deps import client_ip, require_admin
from app.models import (AgentExecution, AuditEvent, PlatformSetting, Project, Run, UsageRecord, User,
                        UserApiCredential, UserSession)

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

Range = Literal["7d", "30d", "90d", "12m", "all"]
Granularity = Literal["day", "week", "month"]
_RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90, "12m": 365}
_DEFAULT_GRAIN = {"7d": "day", "30d": "day", "90d": "week", "12m": "month", "all": "month"}


# ── time helpers ─────────────────────────────────────────────────────────────
def _today() -> date:
    return datetime.now(timezone.utc).date()


def _floor(d: date, grain: str) -> date:
    if grain == "week":
        return d - timedelta(days=d.weekday())  # ISO week (Monday), matches date_trunc('week')
    if grain == "month":
        return d.replace(day=1)
    return d


def _next(d: date, grain: str) -> date:
    if grain == "day":
        return d + timedelta(days=1)
    if grain == "week":
        return d + timedelta(days=7)
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _window(db: Session, rng: str) -> tuple[date, date]:
    """Inclusive [start, end] dates in UTC."""
    end = _today()
    if rng == "all":
        first = db.scalar(select(func.min(User.created_at)))
        start = first.astimezone(timezone.utc).date() if first else end
    else:
        start = end - timedelta(days=_RANGE_DAYS[rng] - 1)
    return start, end


def _start_ts(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _bucket(col, grain: str):
    return cast(func.date_trunc(grain, func.timezone("UTC", col)), Date)


def _buckets(start: date, end: date, grain: str) -> list[date]:
    out, cur = [], _floor(start, grain)
    while cur <= end and len(out) < 2000:
        out.append(cur)
        cur = _next(cur, grain)
    return out


def _series(rows, start: date, end: date, grain: str) -> list[dict]:
    """Zero-fill grouped (bucket, value) rows."""
    values = {r[0]: r[1] for r in rows}
    return [{"bucket": b.isoformat(), "value": int(values.get(b, 0) or 0)} for b in _buckets(start, end, grain)]


def _grain(rng: str, granularity: Optional[str]) -> str:
    return granularity or _DEFAULT_GRAIN[rng]


# ── overview ─────────────────────────────────────────────────────────────────
@router.get("/overview")
def overview(db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    today = _start_ts(_today())

    def users_since(ts: datetime) -> int:
        return db.scalar(select(func.count()).select_from(User).where(User.created_at >= ts)) or 0

    active_30 = db.scalar(select(func.count(func.distinct(UserSession.user_id))).where(UserSession.last_seen_at >= now - timedelta(days=30))) or 0
    active_7 = db.scalar(select(func.count(func.distinct(UserSession.user_id))).where(UserSession.last_seen_at >= now - timedelta(days=7))) or 0
    tokens = db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens), 0),
                               func.coalesce(func.sum(UsageRecord.output_tokens), 0))).one()
    return {
        "total_users": db.scalar(select(func.count()).select_from(User)) or 0,
        "active_accounts": db.scalar(select(func.count()).select_from(User).where(User.is_active.is_(True))) or 0,
        "admins": db.scalar(select(func.count()).select_from(User).where(User.role == "admin")) or 0,
        "new_today": users_since(today),
        "new_7d": users_since(now - timedelta(days=7)),
        "new_30d": users_since(now - timedelta(days=30)),
        "active_users_7d": active_7,
        "active_users_30d": active_30,
        "total_projects": db.scalar(select(func.count()).select_from(Project)) or 0,
        "total_runs": db.scalar(select(func.count()).select_from(Run)) or 0,
        "runs_in_progress": db.scalar(select(func.count()).select_from(Run).where(Run.status == "running")) or 0,
        "total_agent_executions": db.scalar(select(func.count()).select_from(AgentExecution)) or 0,
        "input_tokens": int(tokens[0]),
        "output_tokens": int(tokens[1]),
        "users_with_api_key": db.scalar(select(func.count()).select_from(UserApiCredential)) or 0,
        "generated_at": now.isoformat(),
    }


# ── registrations ────────────────────────────────────────────────────────────
@router.get("/analytics/registrations")
def registrations(range: Range = "30d", granularity: Optional[Granularity] = None, db: Session = Depends(get_db)):
    grain = _grain(range, granularity)
    start, end = _window(db, range)
    b = _bucket(User.created_at, grain)
    rows = db.execute(select(b, func.count()).where(User.created_at >= _start_ts(_floor(start, grain)))
                      .group_by(b).order_by(b)).all()
    series = _series(rows, start, end, grain)
    before = db.scalar(select(func.count()).select_from(User).where(User.created_at < _start_ts(_floor(start, grain)))) or 0
    running = before
    for point in series:
        running += point["value"]
        point["cumulative"] = running
    total_in_range = sum(p["value"] for p in series)
    # Growth: this window vs the equally long window before it (not for "all").
    growth = None
    if range != "all":
        span = (end - start).days + 1
        prev = db.scalar(select(func.count()).select_from(User).where(
            User.created_at >= _start_ts(start - timedelta(days=span)), User.created_at < _start_ts(start))) or 0
        growth = {"previous": prev, "current": total_in_range,
                  "pct": round((total_in_range - prev) / prev * 100, 1) if prev else None}
    return {"range": range, "granularity": grain, "start": start.isoformat(), "end": end.isoformat(),
            "series": series, "total": total_in_range, "baseline": before, "growth": growth}


# ── platform usage ───────────────────────────────────────────────────────────
@router.get("/analytics/usage")
def usage(range: Range = "30d", granularity: Optional[Granularity] = None, db: Session = Depends(get_db)):
    grain = _grain(range, granularity)
    start, end = _window(db, range)
    since = _start_ts(_floor(start, grain))

    pb = _bucket(Project.created_at, grain)
    projects = _series(db.execute(select(pb, func.count()).where(Project.created_at >= since).group_by(pb)).all(), start, end, grain)

    rb = _bucket(Run.started_at, grain)
    run_rows = db.execute(select(rb, Run.status, func.count()).where(Run.started_at >= since).group_by(rb, Run.status)).all()
    statuses = ("completed", "completed_with_issues", "failed", "cancelled", "running")
    runs_series = []
    by_bucket: dict[date, dict[str, int]] = {}
    for bucket, status, count in run_rows:
        by_bucket.setdefault(bucket, {})[status] = count
    for bk in _buckets(start, end, grain):
        row = {"bucket": bk.isoformat(), **{s: by_bucket.get(bk, {}).get(s, 0) for s in statuses}}
        runs_series.append(row)

    totals = dict(db.execute(select(Run.status, func.count()).where(Run.started_at >= since).group_by(Run.status)).all())
    avg_ms = db.scalar(select(func.avg(Run.duration_ms)).where(Run.started_at >= since, Run.duration_ms.is_not(None),
                                                                Run.status.in_(("completed", "completed_with_issues"))))
    ub = _bucket(UsageRecord.created_at, grain)
    tok_rows = db.execute(select(ub, UsageRecord.credential_source,
                                 func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens))
                          .where(UsageRecord.created_at >= since).group_by(ub, UsageRecord.credential_source)).all()
    tok_bucket: dict[date, dict[str, int]] = {}
    for bucket, source, total in tok_rows:
        tok_bucket.setdefault(bucket, {})[source] = int(total or 0)
    tokens_series = [{"bucket": bk.isoformat(), "platform": tok_bucket.get(bk, {}).get("platform", 0),
                      "user": tok_bucket.get(bk, {}).get("user", 0)} for bk in _buckets(start, end, grain)]

    split = db.execute(select(UsageRecord.credential_source, func.sum(UsageRecord.input_tokens), func.sum(UsageRecord.output_tokens),
                              func.count(), func.count(UsageRecord.estimated_cost), func.sum(UsageRecord.estimated_cost))
                       .where(UsageRecord.created_at >= since).group_by(UsageRecord.credential_source)).all()
    sources = {}
    all_priced, cost_total, any_rows = True, 0.0, False
    for source, tin, tout, n, priced, cost in split:
        any_rows = True
        complete = n == priced
        all_priced &= complete
        cost_total += float(cost or 0)
        sources[source] = {"input_tokens": int(tin or 0), "output_tokens": int(tout or 0), "records": n,
                           "estimated_cost": float(cost) if complete and cost is not None else None}
    for source in ("platform", "user"):
        sources.setdefault(source, {"input_tokens": 0, "output_tokens": 0, "records": 0, "estimated_cost": None})

    pricing = bool(get_app_settings().model_pricing)
    return {
        "range": range, "granularity": grain, "start": start.isoformat(), "end": end.isoformat(),
        "projects": projects,
        "runs": runs_series,
        "run_totals": {s: totals.get(s, 0) for s in statuses},
        "avg_run_duration_s": round(float(avg_ms) / 1000, 1) if avg_ms is not None else None,
        "tokens": tokens_series,
        "by_source": sources,
        "pricing_configured": pricing,
        # Only reported when every usage row in the window had a configured price.
        "estimated_cost": round(cost_total, 4) if pricing and any_rows and all_priced else None,
    }


@router.get("/analytics/agents")
def agent_analytics(range: Range = "30d", db: Session = Depends(get_db)):
    start, _ = _window(db, range)
    since = _start_ts(start)
    rows = db.execute(
        select(AgentExecution.agent_name,
               func.count(),
               func.sum(case((AgentExecution.execution_status == "succeeded", 1), else_=0)),
               func.sum(case((AgentExecution.execution_status == "failed", 1), else_=0)),
               func.sum(case((AgentExecution.execution_status == "cancelled", 1), else_=0)),
               func.avg(AgentExecution.duration_ms),
               func.percentile_cont(0.95).within_group(AgentExecution.duration_ms))
        .where(AgentExecution.started_at >= since).group_by(AgentExecution.agent_name)
    ).all()
    tokens = dict(db.execute(select(UsageRecord.agent_name, func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens))
                             .where(UsageRecord.created_at >= since, UsageRecord.agent_name.is_not(None))
                             .group_by(UsageRecord.agent_name)).all())
    found = {r[0]: r for r in rows}
    agents = []
    for name in ("planner", "architect", "coder", "validator"):
        r = found.get(name)
        agents.append({
            "agent": name,
            "executions": int(r[1]) if r else 0,
            "succeeded": int(r[2] or 0) if r else 0,
            "failed": int(r[3] or 0) if r else 0,
            "cancelled": int(r[4] or 0) if r else 0,
            "avg_duration_ms": int(r[5]) if r and r[5] is not None else None,
            "p95_duration_ms": int(r[6]) if r and r[6] is not None else None,
            "tokens": int(tokens.get(name) or 0),
        })
    failures = db.execute(select(Run.error_code, func.count()).where(Run.started_at >= since, Run.status == "failed")
                          .group_by(Run.error_code).order_by(func.count().desc()).limit(10)).all()
    repair = db.execute(select(func.avg(Run.repair_rounds), func.count())
                        .where(Run.started_at >= since, Run.status.in_(("completed", "completed_with_issues")))).one()
    passed = db.scalar(select(func.count()).select_from(Run).where(Run.started_at >= since, Run.validation_passed.is_(True))) or 0
    return {"range": range, "agents": agents,
            "failure_reasons": [{"code": c or "unknown", "count": n} for c, n in failures],
            "avg_repair_rounds": round(float(repair[0]), 2) if repair[0] is not None else None,
            "finished_runs": int(repair[1] or 0), "validation_passed_runs": passed}


# ── user management ──────────────────────────────────────────────────────────
@router.get("/users")
def list_users(
    q: str = Query("", max_length=120),
    role: Optional[Literal["admin", "user"]] = None,
    status: Optional[Literal["active", "inactive"]] = None,
    key: Optional[Literal["set", "missing"]] = None,
    sort: Literal["newest", "oldest", "last_login", "name"] = "newest",
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(25, ge=5, le=100),
    db: Session = Depends(get_db),
):
    stmt = select(User)
    if q.strip():
        like = f"%{q.strip().lower().replace('%', '').replace('_', '')}%"
        stmt = stmt.where(or_(func.lower(User.full_name).like(like), User.email.like(like)))
    if role:
        stmt = stmt.where(User.role == role)
    if status:
        stmt = stmt.where(User.is_active.is_(status == "active"))
    if key:
        has = select(UserApiCredential.id).where(UserApiCredential.user_id == User.id).exists()
        stmt = stmt.where(has if key == "set" else ~has)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    order = {"newest": User.created_at.desc(), "oldest": User.created_at.asc(),
             "last_login": User.last_login_at.desc().nulls_last(), "name": func.lower(User.full_name).asc()}[sort]
    users = db.scalars(stmt.order_by(order, User.id).offset((page - 1) * page_size).limit(page_size)).all()
    ids = [u.id for u in users]
    pcount = dict(db.execute(select(Project.user_id, func.count()).where(Project.user_id.in_(ids)).group_by(Project.user_id)).all()) if ids else {}
    rcount = dict(db.execute(select(Run.user_id, func.count()).where(Run.user_id.in_(ids)).group_by(Run.user_id)).all()) if ids else {}
    keys = set(db.scalars(select(UserApiCredential.user_id).where(UserApiCredential.user_id.in_(ids)))) if ids else set()
    return {
        "total": total, "page": page, "page_size": page_size,
        "users": [{**user_public(u), "projects": pcount.get(u.id, 0), "runs": rcount.get(u.id, 0),
                   "has_api_key": u.id in keys} for u in users],
    }


def _target(db: Session, user_id: str) -> User:
    try:
        uid = uuid.UUID(user_id)
    except ValueError:
        raise ChefError("not_found", "User not found.") from None
    user = db.get(User, uid)
    if user is None:
        raise ChefError("not_found", "User not found.")
    return user


@router.get("/users/{user_id}")
def user_detail(user_id: str, db: Session = Depends(get_db)):
    user = _target(db, user_id)
    cred = db.scalar(select(UserApiCredential).where(UserApiCredential.user_id == user.id))
    runs = dict(db.execute(select(Run.status, func.count()).where(Run.user_id == user.id).group_by(Run.status)).all())
    tokens = db.execute(select(func.coalesce(func.sum(UsageRecord.input_tokens), 0), func.coalesce(func.sum(UsageRecord.output_tokens), 0))
                        .where(UsageRecord.user_id == user.id)).one()
    projects = db.execute(select(Project.id, Project.name, Project.created_at, Project.updated_at)
                          .where(Project.user_id == user.id).order_by(Project.updated_at.desc()).limit(10)).all()
    events = db.scalars(select(AuditEvent).where(or_(AuditEvent.target_user_id == user.id, AuditEvent.actor_user_id == user.id))
                        .order_by(AuditEvent.created_at.desc()).limit(15)).all()
    sessions = db.scalar(select(func.count()).select_from(UserSession).where(
        UserSession.user_id == user.id, UserSession.revoked_at.is_(None), UserSession.expires_at > func.now())) or 0
    return {
        "user": user_public(user),
        # Admins see only whether a key exists and its status — never the key or its hint.
        "api_key": {"configured": cred is not None, "status": cred.key_status if cred else None},
        "runs": runs,
        "input_tokens": int(tokens[0]), "output_tokens": int(tokens[1]),
        "active_sessions": sessions,
        "project_count": db.scalar(select(func.count()).select_from(Project).where(Project.user_id == user.id)) or 0,
        "locked": bool(user.locked_until and user.locked_until > datetime.now(timezone.utc)),
        # Project names only: admins don't browse users' code or prompts.
        "recent_projects": [{"id": str(p.id), "name": p.name, "created_at": p.created_at.isoformat(),
                             "updated_at": p.updated_at.isoformat()} for p in projects],
        "recent_events": [_event_view(e, {}) for e in events],
    }


class StatusBody(BaseModel):
    is_active: bool


class RoleBody(BaseModel):
    role: Literal["admin", "user"]
    confirm_email: str = Field(..., min_length=3, max_length=254)


def _active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == "admin", User.is_active.is_(True))) or 0


@router.patch("/users/{user_id}/status")
def set_status(user_id: str, body: StatusBody, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, user_id)
    if user.id == admin.id:
        raise ChefError("forbidden", "You can't change the status of your own account.")
    if not body.is_active and user.role == "admin" and _active_admins(db) <= 1:
        raise ChefError("last_admin", "At least one active administrator is required.")
    if user.is_active != body.is_active:
        user.is_active = body.is_active
        if not body.is_active:
            db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                       .values(revoked_at=func.now()))
        else:
            user.locked_until, user.failed_login_count = None, 0
        audit(db, "admin.user_activated" if body.is_active else "admin.user_deactivated",
              actor_id=admin.id, target_id=user.id, ip=client_ip(request), severity="warning")
    return {"user": user_public(user)}


@router.patch("/users/{user_id}/role")
def set_role(user_id: str, body: RoleBody, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, user_id)
    if body.confirm_email.strip().lower() != user.email:
        raise ChefError("validation_error", "Type the user's email address to confirm the role change.")
    if user.id == admin.id:
        raise ChefError("forbidden", "You can't change your own role.")
    if user.role == "admin" and body.role == "user" and _active_admins(db) <= 1:
        raise ChefError("last_admin", "At least one active administrator is required.")
    if user.role != body.role:
        previous = user.role
        user.role = body.role
        # Force re-authentication so no session keeps the old privileges in a client cache.
        db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
                   .values(revoked_at=func.now()))
        audit(db, "admin.role_changed", actor_id=admin.id, target_id=user.id, ip=client_ip(request),
              severity="critical", previous=previous, new=body.role)
    return {"user": user_public(user)}


@router.post("/users/{user_id}/unlock")
def unlock(user_id: str, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _target(db, user_id)
    user.locked_until, user.failed_login_count = None, 0
    audit(db, "admin.user_unlocked", actor_id=admin.id, target_id=user.id, ip=client_ip(request))
    return {"user": user_public(user)}


# ── activity ─────────────────────────────────────────────────────────────────
_CATEGORIES = {
    "registrations": ["user.registered", "user.email_verified", "user.deleted_self"],
    "logins": ["auth.login", "auth.logout"],
    "security": ["auth.login_failed", "auth.login_blocked", "auth.account_locked", "auth.login_disabled_account",
                 "auth.password_changed", "auth.password_change_failed", "auth.password_reset", "credential.saved", "credential.removed",
                 "credential.validated"],
    "admin": ["admin.user_activated", "admin.user_deactivated", "admin.role_changed", "admin.user_unlocked",
              "admin.settings_changed", "admin.created"],
    "runs": ["run.failed"],
}


def _event_view(e: AuditEvent, emails: dict) -> dict:
    return {"id": str(e.id), "type": e.event_type, "severity": e.severity, "created_at": e.created_at.isoformat(),
            "actor": emails.get(e.actor_user_id), "target": emails.get(e.target_user_id),
            "actor_id": str(e.actor_user_id) if e.actor_user_id else None,
            "target_id": str(e.target_user_id) if e.target_user_id else None,
            "ip": e.ip, "details": e.details}


@router.get("/activity")
def activity(
    category: Optional[Literal["registrations", "logins", "security", "admin", "runs"]] = None,
    severity: Optional[Literal["info", "warning", "critical"]] = None,
    range: Range = "30d",
    page: int = Query(1, ge=1, le=10_000),
    page_size: int = Query(50, ge=10, le=200),
    db: Session = Depends(get_db),
):
    start, _ = _window(db, range)
    stmt = select(AuditEvent).where(AuditEvent.created_at >= _start_ts(start))
    if category:
        stmt = stmt.where(AuditEvent.event_type.in_(_CATEGORIES[category]))
    if severity:
        stmt = stmt.where(AuditEvent.severity == severity)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    events = db.scalars(stmt.order_by(AuditEvent.created_at.desc()).offset((page - 1) * page_size).limit(page_size)).all()
    ids = {i for e in events for i in (e.actor_user_id, e.target_user_id) if i}
    emails = dict(db.execute(select(User.id, User.email).where(User.id.in_(ids))).all()) if ids else {}

    # Run outcomes come from the runs table (not duplicated into the audit log).
    recent_runs = []
    if category in (None, "runs"):
        rows = db.execute(select(Run.id, Run.status, Run.started_at, Run.duration_ms, Run.error_code, Run.credential_source, User.email)
                          .join(User, User.id == Run.user_id).where(Run.started_at >= _start_ts(start))
                          .order_by(Run.started_at.desc()).limit(20)).all()
        recent_runs = [{"id": str(r[0]), "status": r[1], "started_at": r[2].isoformat(),
                        "duration_s": round(r[3] / 1000, 1) if r[3] is not None else None,
                        "error_code": r[4], "credential_source": r[5], "user": r[6]} for r in rows]
    return {"total": total, "page": page, "page_size": page_size,
            "events": [_event_view(e, emails) for e in events], "recent_runs": recent_runs}


# ── settings ─────────────────────────────────────────────────────────────────
class SettingsBody(BaseModel):
    registration_open: Optional[bool] = None


@router.get("/settings")
def get_platform_settings(db: Session = Depends(get_db)):
    s, a = get_app_settings(), get_settings()
    row = db.get(PlatformSetting, "registration_open")
    return {
        "registration_open": True if row is None else bool(row.value),
        "environment": s.env,
        "model": a.model, "stt_model": a.stt_model, "tts_model": a.tts_model,
        "platform_key_configured": a.openai_configured,
        "encryption_configured": s.encryption_configured,
        "email_configured": s.email_enabled,
        "email_verification_required": s.require_email_verification and s.email_enabled,
        "pricing_configured": bool(s.model_pricing),
        "max_concurrent_runs": s.max_concurrent_runs,
        "max_runs_per_user": s.max_runs_per_user,
        "session_idle_minutes": s.session_idle_minutes,
        "session_max_days": s.session_max_days,
        "login_max_failures": s.login_max_failures,
        "login_lockout_minutes": s.login_lockout_minutes,
    }


@router.patch("/settings")
def patch_platform_settings(body: SettingsBody, request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if body.registration_open is not None:
        row = db.get(PlatformSetting, "registration_open")
        if row is None:
            db.add(PlatformSetting(key="registration_open", value=body.registration_open, updated_by=admin.id))
        else:
            row.value, row.updated_by = body.registration_open, admin.id
        audit(db, "admin.settings_changed", actor_id=admin.id, ip=client_ip(request), severity="warning",
              registration_open=body.registration_open)
    db.flush()
    return get_platform_settings(db)
