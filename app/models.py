"""Relational schema.

Tenant isolation is enforced by the schema itself: every child of a project
references ``(project_id, user_id)`` → ``projects(id, user_id)``, so a row can
never associate one user's run, conversation, execution or usage with
another user's project.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer,
    LargeBinary, Numeric, String, Text, UniqueConstraint, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base

ROLES = ("admin", "user")
KEY_STATUSES = ("valid", "invalid", "unverified")
PROJECT_STATUSES = ("idle", "running")
RUN_STATUSES = ("running", "completed", "completed_with_issues", "failed", "cancelled")
EXEC_STATUSES = ("running", "succeeded", "failed", "cancelled")
CREDENTIAL_SOURCES = ("platform", "user")
USAGE_KINDS = ("chat", "transcription", "speech", "key_validation")


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _in(col: str, values: tuple[str, ...]) -> str:
    return f"{col} IN ({', '.join(repr(v) for v in values)})"


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = _uuid()
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, server_default="user")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    email_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    must_change_password: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    failed_login_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))

    credential: Mapped[Optional["UserApiCredential"]] = relationship(back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)

    __table_args__ = (
        CheckConstraint(_in("role", ROLES), name="ck_users_role"),
        CheckConstraint("email = lower(email)", name="ck_users_email_lower"),
        Index("uq_users_email", "email", unique=True),
        Index("ix_users_created_at", "created_at"),
    )

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class UserSession(Base):
    __tablename__ = "user_sessions"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    csrf_token: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created()
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    ip: Mapped[Optional[str]] = mapped_column(String(64))
    user_agent: Mapped[Optional[str]] = mapped_column(String(300))

    __table_args__ = (
        Index("uq_user_sessions_token_hash", "token_hash", unique=True),
        Index("ix_user_sessions_user_id", "user_id"),
        Index("ix_user_sessions_last_seen", "last_seen_at"),
    )


class UserApiCredential(Base):
    __tablename__ = "user_api_credentials"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    encrypted_api_key: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_version: Mapped[int] = mapped_column(Integer, nullable=False)
    key_hint: Mapped[str] = mapped_column(String(16), nullable=False)
    key_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unverified")
    last_validated_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    user: Mapped[User] = relationship(back_populates="credential")

    __table_args__ = (
        CheckConstraint(_in("key_status", KEY_STATUSES), name="ck_credentials_status"),
        Index("uq_user_api_credentials_user", "user_id", unique=True),
    )


class EmailVerificationToken(Base):
    __tablename__ = "email_verification_tokens"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _created()

    __table_args__ = (
        Index("uq_email_tokens_hash", "token_hash", unique=True),
        Index("ix_email_tokens_user", "user_id"),
    )


class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, server_default="Untitled project")
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    techstack: Mapped[str] = mapped_column(String(300), nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="idle")
    storage_path: Mapped[str] = mapped_column(String(300), nullable=False)
    plan: Mapped[Optional[dict[str, Any]]] = mapped_column(JSONB)
    integration_contract: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    file_summaries: Mapped[dict[str, str]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        CheckConstraint(_in("status", PROJECT_STATUSES), name="ck_projects_status"),
        UniqueConstraint("id", "user_id", name="uq_projects_id_user"),
        Index("ix_projects_user_updated", "user_id", "updated_at"),
        Index("ix_projects_created_at", "created_at"),
    )


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    __table_args__ = (
        ForeignKeyConstraint(["project_id", "user_id"], ["projects.id", "projects.user_id"], ondelete="CASCADE",
                             name="fk_conversations_project_owner"),
        UniqueConstraint("id", "user_id", name="uq_conversations_id_user"),
        Index("uq_conversations_project", "project_id", unique=True),
    )


class Run(Base):
    """One request/response exchange in a project's conversation."""

    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    conversation_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="running")
    via_voice: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    credential_source: Mapped[str] = mapped_column(String(10), nullable=False)
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    files_changed: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    repair_rounds: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    validation_passed: Mapped[Optional[bool]] = mapped_column(Boolean)
    error_code: Mapped[Optional[str]] = mapped_column(String(40))
    error_message: Mapped[Optional[str]] = mapped_column(String(400))
    started_at: Mapped[datetime] = _created()
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(_in("status", RUN_STATUSES), name="ck_runs_status"),
        CheckConstraint(_in("mode", ("create", "modify")), name="ck_runs_mode"),
        CheckConstraint(_in("credential_source", CREDENTIAL_SOURCES), name="ck_runs_source"),
        ForeignKeyConstraint(["project_id", "user_id"], ["projects.id", "projects.user_id"], ondelete="CASCADE",
                             name="fk_runs_project_owner"),
        ForeignKeyConstraint(["conversation_id", "user_id"], ["conversations.id", "conversations.user_id"], ondelete="CASCADE",
                             name="fk_runs_conversation_owner"),
        UniqueConstraint("id", "user_id", name="uq_runs_id_user"),
        Index("ix_runs_project_started", "project_id", "started_at"),
        Index("ix_runs_user_status", "user_id", "status"),
        Index("ix_runs_started_at", "started_at"),
    )


class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    run_id: Mapped[uuid.UUID] = mapped_column(nullable=False)
    agent_name: Mapped[str] = mapped_column(String(20), nullable=False)
    task_ref: Mapped[Optional[str]] = mapped_column(String(300))
    execution_status: Mapped[str] = mapped_column(String(12), nullable=False, server_default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[Optional[int]] = mapped_column(Integer)

    __table_args__ = (
        CheckConstraint(_in("agent_name", ("planner", "architect", "coder", "validator")), name="ck_exec_agent"),
        CheckConstraint(_in("execution_status", EXEC_STATUSES), name="ck_exec_status"),
        ForeignKeyConstraint(["project_id", "user_id"], ["projects.id", "projects.user_id"], ondelete="CASCADE",
                             name="fk_exec_project_owner"),
        ForeignKeyConstraint(["run_id", "user_id"], ["runs.id", "runs.user_id"], ondelete="CASCADE",
                             name="fk_exec_run_owner"),
        Index("ix_exec_started_at", "started_at"),
        Index("ix_exec_run", "run_id"),
        Index("ix_exec_agent_status", "agent_name", "execution_status"),
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"

    id: Mapped[uuid.UUID] = _uuid()
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column()
    run_id: Mapped[Optional[uuid.UUID]] = mapped_column()
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    agent_name: Mapped[Optional[str]] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    estimated_cost: Mapped[Optional[float]] = mapped_column(Numeric(12, 6))
    credential_source: Mapped[str] = mapped_column(String(10), nullable=False)
    created_at: Mapped[datetime] = _created()

    __table_args__ = (
        CheckConstraint(_in("kind", USAGE_KINDS), name="ck_usage_kind"),
        CheckConstraint(_in("credential_source", CREDENTIAL_SOURCES), name="ck_usage_source"),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0", name="ck_usage_tokens"),
        ForeignKeyConstraint(["project_id", "user_id"], ["projects.id", "projects.user_id"], ondelete="CASCADE",
                             name="fk_usage_project_owner"),
        ForeignKeyConstraint(["run_id", "user_id"], ["runs.id", "runs.user_id"], ondelete="CASCADE",
                             name="fk_usage_run_owner"),
        Index("ix_usage_user_created", "user_id", "created_at"),
        Index("ix_usage_created_at", "created_at"),
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[uuid.UUID] = _uuid()
    actor_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    target_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, server_default="info")
    ip: Mapped[Optional[str]] = mapped_column(String(64))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    created_at: Mapped[datetime] = _created()

    __table_args__ = (
        CheckConstraint(_in("severity", ("info", "warning", "critical")), name="ck_audit_severity"),
        Index("ix_audit_created_at", "created_at"),
        Index("ix_audit_type_created", "event_type", "created_at"),
    )


class RateLimitHit(Base):
    """One counted request for a rate-limit bucket (login, register, voice, …).

    Stored in PostgreSQL so limits hold across server processes, restarts and
    serverless instances. ``key_hash`` is a SHA-256 of the bucket and key (an IP
    address or user id), so raw IPs are not stored here. Rows older than the
    longest window are deleted.
    """
    __tablename__ = "rate_limit_hits"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bucket: Mapped[str] = mapped_column(String(32), nullable=False)
    key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = _created()

    __table_args__ = (
        Index("ix_rate_limit_lookup", "bucket", "key_hash", "created_at"),
        Index("ix_rate_limit_created_at", "created_at"),
    )


class PlatformSetting(Base):
    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
    updated_by: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
