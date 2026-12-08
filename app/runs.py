"""Projects and runs: ownership, locking, concurrency limits and persistence.

Every lookup is scoped by the authenticated user's id; a project id belonging
to someone else behaves exactly like one that doesn't exist (404).
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from agent.config import get_settings
from agent.errors import ChefError
from agent.events import now_ms
from agent.llm import Credential
from agent.runner import RunOutcome, run_chef, validate_prompt
from agent.states import Plan, ProjectContext
from agent.workspace import Workspace, storage_path_for
from app.audit import audit
from app.config import get_app_settings
from app.credentials import mark_key_invalid, resolve_credential
from app.db import session_scope
from app.models import AgentExecution, Conversation, Project, Run, UsageRecord, User
from app.usage import record_usage

log = logging.getLogger("chef.runs")

AGENTS = ("planner", "architect", "coder", "validator")
STALE_LOCK = timedelta(hours=3)


# ── ownership ────────────────────────────────────────────────────────────────
def parse_project_id(raw: str) -> uuid.UUID:
    try:
        return uuid.UUID(str(raw))
    except ValueError:
        raise ChefError("not_found", "Project not found.") from None


def get_owned_project(db: Session, user: User, project_id: str | uuid.UUID) -> Project:
    pid = project_id if isinstance(project_id, uuid.UUID) else parse_project_id(project_id)
    project = db.scalar(select(Project).where(Project.id == pid, Project.user_id == user.id))
    if project is None:
        raise ChefError("not_found", "Project not found.")
    return project


def workspace_of(project: Project) -> Workspace:
    return Workspace(project.storage_path)


# ── serialisation (shapes match the frontend's ProjectCard / ProjectDetail / RunRecord) ──
def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def run_record(run: Run, tokens: dict[str, int] | None = None) -> dict:
    return {
        "run_id": str(run.id),
        "prompt": run.prompt,
        "mode": run.mode,
        "status": run.status,
        "via_voice": run.via_voice,
        "started_at": _iso(run.started_at),
        "finished_at": _iso(run.finished_at),
        "elapsed_s": round(run.duration_ms / 1000, 1) if run.duration_ms is not None else None,
        "files_changed": run.files_changed or [],
        "repair_rounds": run.repair_rounds,
        "validation_passed": run.validation_passed,
        "issues": run.issues or [],
        "summary": run.summary,
        "error": ({"code": run.error_code, "message": run.error_message or "", "retryable": False}
                  if run.error_code else None),
        "tokens": tokens or {},
        "credential_source": run.credential_source,
        "model": run.model,
    }


def _tokens_by_run(db: Session, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    if not run_ids:
        return {}
    rows = db.execute(
        select(UsageRecord.run_id, UsageRecord.agent_name,
               func.sum(UsageRecord.input_tokens + UsageRecord.output_tokens))
        .where(UsageRecord.run_id.in_(run_ids)).group_by(UsageRecord.run_id, UsageRecord.agent_name)
    ).all()
    out: dict[uuid.UUID, dict[str, int]] = {}
    for run_id, agent, total in rows:
        out.setdefault(run_id, {})[agent or "other"] = int(total or 0)
    return out


def project_cards(db: Session, user: User, q: str = "", limit: int = 200) -> list[dict]:
    stmt = select(Project).where(Project.user_id == user.id)
    if q.strip():
        like = f"%{q.strip()[:80].replace('%', '').replace('_', '')}%"
        stmt = stmt.where(Project.name.ilike(like) | Project.description.ilike(like))
    projects = db.scalars(stmt.order_by(Project.updated_at.desc()).limit(limit)).all()
    if not projects:
        return []
    ids = [p.id for p in projects]
    counts = dict(db.execute(select(Run.project_id, func.count()).where(Run.project_id.in_(ids)).group_by(Run.project_id)).all())
    last_rows = db.execute(
        select(Run.project_id, Run.status)
        .distinct(Run.project_id).where(Run.project_id.in_(ids)).order_by(Run.project_id, Run.started_at.desc())
    ).all()
    last = dict(last_rows)
    return [{
        "id": str(p.id), "name": p.name, "description": p.description, "techstack": p.techstack,
        "created_at": _iso(p.created_at), "updated_at": _iso(p.updated_at),
        "run_count": counts.get(p.id, 0), "file_count": len(p.file_summaries or {}),
        "last_status": last.get(p.id), "running": p.status == "running",
    } for p in projects]


def project_detail(db: Session, project: Project) -> dict:
    runs = db.scalars(select(Run).where(Run.project_id == project.id).order_by(Run.started_at)).all()
    tokens = _tokens_by_run(db, [r.id for r in runs])
    ws = workspace_of(project)
    return {
        "id": str(project.id), "name": project.name, "description": project.description,
        "techstack": project.techstack, "created_at": _iso(project.created_at), "updated_at": _iso(project.updated_at),
        "plan": project.plan, "integration_contract": project.integration_contract,
        "file_summaries": project.file_summaries or {},
        "runs": [run_record(r, tokens.get(r.id)) for r in runs],
        "files": ws.file_entries(project.file_summaries),
        "running": project.status == "running",
        # The server filesystem path is never sent to clients.
        "path": "",
    }


def project_context(db: Session, project: Project) -> ProjectContext:
    prompts = db.scalars(select(Run.prompt).where(Run.project_id == project.id, Run.status != "failed")
                         .order_by(Run.started_at)).all()
    return ProjectContext(
        previous_plan=Plan.model_validate(project.plan) if project.plan else None,
        integration_contract=project.integration_contract,
        file_summaries=project.file_summaries or {},
        existing_files=workspace_of(project).list_files(),
        previous_requests=list(prompts),
    )


# ── concurrency ──────────────────────────────────────────────────────────────
class _Slots:
    """Process-wide cap on simultaneous runs (CHEF_MAX_CONCURRENT_RUNS)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.active = 0

    def acquire(self) -> None:
        with self._lock:
            if self.active >= get_app_settings().max_concurrent_runs:
                raise ChefError("server_busy", "Chef is at capacity right now. Please try again in a minute.", retryable=True)
            self.active += 1

    def release(self) -> None:
        with self._lock:
            self.active = max(0, self.active - 1)


slots = _Slots()


def _lock_project(db: Session, project: Project) -> None:
    """Atomically flip idle → running (works across server processes)."""
    got = db.execute(
        update(Project)
        .where(Project.id == project.id, Project.user_id == project.user_id,
               (Project.status == "idle") | (Project.updated_at < func.now() - text(f"interval '{int(STALE_LOCK.total_seconds())} seconds'")))
        .values(status="running", updated_at=func.now())
        .returning(Project.id)
    ).first()
    if got is None:
        raise ChefError("busy", "This project already has a run in progress.")


def release_project(db: Session, project_id: uuid.UUID) -> None:
    db.execute(update(Project).where(Project.id == project_id).values(status="idle"))


# ── run lifecycle ────────────────────────────────────────────────────────────
@dataclass
class PreparedRun:
    user_id: uuid.UUID
    project_id: uuid.UUID
    run_id: uuid.UUID
    prompt: str
    mode: str
    credential: Credential
    context: ProjectContext
    storage_path: str
    model: str


def prepare_run(db: Session, user: User, prompt: str, project_id: Optional[str], via_voice: bool = False) -> PreparedRun:
    """Validate, authorise and reserve a run. Commits so the lock is visible to other workers."""
    prompt = validate_prompt(prompt)
    credential = resolve_credential(db, user)  # role-based; raises if a user has no key
    running = db.scalar(select(func.count()).select_from(Run).where(
        Run.user_id == user.id, Run.status == "running",
        Run.started_at > func.now() - text(f"interval '{int(STALE_LOCK.total_seconds())} seconds'")))
    if running >= get_app_settings().max_runs_per_user:
        raise ChefError("busy", "You already have a run in progress. Wait for it to finish or stop it first.")

    if project_id:
        project = get_owned_project(db, user, project_id)
        conversation = db.scalar(select(Conversation).where(Conversation.project_id == project.id))
    else:
        pid = uuid.uuid4()
        project = Project(id=pid, user_id=user.id, storage_path=storage_path_for(user.id, pid))
        db.add(project)
        db.flush()
        conversation = None
    if conversation is None:
        conversation = Conversation(user_id=user.id, project_id=project.id)
        db.add(conversation)
        db.flush()

    _lock_project(db, project)
    mode = "modify" if project.plan else "create"
    context = project_context(db, project) if mode == "modify" else ProjectContext()
    model = get_settings().model
    run = Run(user_id=user.id, project_id=project.id, conversation_id=conversation.id, prompt=prompt, mode=mode,
              via_voice=via_voice, credential_source=credential.source, model=model)
    db.add(run)
    db.flush()
    workspace_of(project).ensure()
    db.commit()
    return PreparedRun(user_id=user.id, project_id=project.id, run_id=run.id, prompt=prompt, mode=mode,
                       credential=credential, context=context, storage_path=project.storage_path, model=model)


@dataclass
class _Exec:
    agent: str
    started: datetime
    t0: float
    task_ref: Optional[str] = None


@dataclass
class ExecutionTracker:
    """Derives agent executions and token usage from the real event stream."""

    open: dict[str, _Exec] = field(default_factory=dict)
    done: list[tuple[_Exec, str, datetime, int]] = field(default_factory=list)
    tokens: dict[str, list[int]] = field(default_factory=dict)

    def observe(self, event: dict) -> None:
        kind, agent = event.get("type"), event.get("agent")
        if kind == "agent_started" and agent in AGENTS and agent not in self.open:
            self.open[agent] = _Exec(agent, datetime.now(timezone.utc), time.perf_counter())
        elif kind == "task_started" and "coder" in self.open:
            self.open["coder"].task_ref = str(event.get("filepath") or "")[:300] or None
        elif kind == "node_completed" and event.get("node") in self.open:
            self._close(event["node"], "succeeded")
        elif kind == "llm_call" and agent in AGENTS:
            t = self.tokens.setdefault(agent, [0, 0])
            t[0] += int(event.get("input_tokens") or 0)
            t[1] += int(event.get("output_tokens") or 0)

    def _close(self, agent: str, status: str) -> None:
        ex = self.open.pop(agent)
        self.done.append((ex, status, datetime.now(timezone.utc), int((time.perf_counter() - ex.t0) * 1000)))

    def close_all(self, status: str) -> None:
        for agent in list(self.open):
            self._close(agent, status)

    def by_agent(self) -> dict[str, int]:
        return {a: t[0] + t[1] for a, t in self.tokens.items()}


def execute_run(prep: PreparedRun, on_event: Callable[[dict], None], cancel_event: Optional[threading.Event] = None,
                max_repair_rounds: Optional[int] = None, graph=None) -> dict:
    """Run the workflow in the current thread, persist the outcome, release the lock. Never raises."""
    tracker = ExecutionTracker()

    def sink(event: dict) -> None:
        tracker.observe(event)
        on_event(event)

    on_event({"type": "run_started", "ts": now_ms(), "run_id": str(prep.run_id), "project_id": str(prep.project_id),
              "mode": prep.mode, "prompt": prep.prompt,
              "max_repair_rounds": get_settings().max_repair_rounds if max_repair_rounds is None else max_repair_rounds})
    outcome: Optional[RunOutcome] = None
    try:
        outcome = run_chef(prep.prompt, workspace=Workspace(prep.storage_path), credential=prep.credential,
                           on_event=sink, context=prep.context, mode=prep.mode,  # type: ignore[arg-type]
                           cancel_event=cancel_event, max_repair_rounds=max_repair_rounds, graph=graph)
    except ChefError as exc:  # e.g. prompt validation; run_chef itself doesn't raise for run failures
        outcome = RunOutcome(status="failed", error=exc)
        on_event({"type": "error", "ts": now_ms(), **exc.to_dict()})
    except Exception:  # pragma: no cover - defensive
        log.exception("Run crashed")
        outcome = RunOutcome(status="failed", error=ChefError("internal_error", "Unexpected server error."))
    finally:
        tracker.close_all("cancelled" if outcome and outcome.status == "cancelled" else "failed")

    try:
        record, detail = _persist(prep, outcome, tracker)
        on_event({"type": "run_completed", "ts": now_ms(), "run": record, "project": detail})
        return record
    except Exception:
        log.exception("Persisting run failed")
        with session_scope() as db:
            db.execute(update(Run).where(Run.id == prep.run_id).values(
                status="failed", error_code="internal_error", error_message="Could not save the run.",
                finished_at=func.now()))
            release_project(db, prep.project_id)
        return {}


def _persist(prep: PreparedRun, outcome: RunOutcome, tracker: ExecutionTracker) -> tuple[dict, dict]:
    with session_scope() as db:
        run = db.get(Run, prep.run_id)
        project = db.get(Project, prep.project_id)
        assert run is not None and project is not None and run.user_id == project.user_id == prep.user_id
        run.status = outcome.status
        run.summary = outcome.summary
        run.files_changed = list(outcome.files_changed)
        run.issues = [i.model_dump() for i in outcome.issues]
        run.repair_rounds = outcome.repair_rounds
        run.validation_passed = outcome.validation_passed
        run.finished_at = datetime.now(timezone.utc)
        run.duration_ms = int(outcome.elapsed_s * 1000)
        if outcome.error:
            run.error_code, run.error_message = outcome.error.code, outcome.error.message[:400]

        if outcome.status in ("completed", "completed_with_issues") and outcome.plan:
            plan = outcome.plan
            project.plan = plan.model_dump()
            project.name, project.description, project.techstack = plan.name[:200], plan.description, plan.techstack[:300]
            if outcome.integration_contract:
                project.integration_contract = outcome.integration_contract
        elif outcome.plan and project.plan is None:
            project.name = outcome.plan.name[:200]  # a failed first run still gets a recognisable name
        if outcome.file_summaries:
            project.file_summaries = {**(project.file_summaries or {}), **outcome.file_summaries}

        for ex, status, completed, ms in tracker.done:
            db.add(AgentExecution(user_id=prep.user_id, project_id=prep.project_id, run_id=prep.run_id,
                                  agent_name=ex.agent, task_ref=ex.task_ref, execution_status=status,
                                  started_at=ex.started, completed_at=completed, duration_ms=ms))
        for agent, (tin, tout) in tracker.tokens.items():
            if tin or tout:
                record_usage(db, user_id=prep.user_id, kind="chat", model=prep.model, credential_source=prep.credential.source,
                             input_tokens=tin, output_tokens=tout, agent_name=agent,
                             project_id=prep.project_id, run_id=prep.run_id)

        if outcome.error and prep.credential.source == "user" and outcome.error.code in ("auth_failed", "permission_denied"):
            mark_key_invalid(db, prep.user_id)
        if outcome.status == "failed":
            audit(db, "run.failed", actor_id=prep.user_id, project_id=str(prep.project_id), run_id=str(prep.run_id),
                  error_code=outcome.error.code if outcome.error else None)
        project.status = "idle"
        project.updated_at = datetime.now(timezone.utc)
        db.flush()
        return run_record(run, tracker.by_agent()), project_detail(db, project)


def delete_project(db: Session, project: Project) -> None:
    if project.status == "running" and project.updated_at > datetime.now(timezone.utc) - STALE_LOCK:
        raise ChefError("busy", "This project has a run in progress.")
    ws = workspace_of(project)
    db.delete(project)
    db.flush()
    ws.delete()


def recover_interrupted_runs(single_instance: bool) -> int:
    """At startup, close runs/locks left behind by a crashed or restarted process.

    With one server process (CHEF_SINGLE_INSTANCE=true) every "running" row is
    an orphan. With several processes only rows older than the stale threshold
    are, since others may belong to a sibling process.
    """
    with session_scope() as db:
        cutoff = datetime.now(timezone.utc) - (timedelta(0) if single_instance else STALE_LOCK)
        res = db.execute(update(Run).where(Run.status == "running", Run.started_at < cutoff).values(
            status="failed", error_code="interrupted", error_message="The server restarted during this run.",
            finished_at=func.now()))
        db.execute(update(Project).where(Project.status == "running", Project.updated_at < cutoff).values(status="idle"))
        return res.rowcount or 0
