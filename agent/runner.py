"""Executes one Chef run against a workspace and streams its events.

The graph is consumed with ``stream_mode=["custom", "updates"]``:
* ``custom``  – domain events published by the nodes (agent_started, task_completed, …)
* ``updates`` – LangGraph's own notification that a node finished, re-emitted as
  ``node_completed``.
Both are forwarded to ``on_event``; nothing is synthesised on a timer.
"""

from __future__ import annotations

import logging
import threading
import time
import uuid
from typing import Callable, Literal, Optional

from agent.config import get_settings
from agent.errors import ChefError, RunCancelled, to_chef_error
from agent.events import now_ms
from agent.states import Plan, ProjectContext
from agent.workspace import RunRecord, Workspace, utcnow

log = logging.getLogger("chef.runner")

EventSink = Callable[[dict], None]
MAX_PROMPT_CHARS = 6000


def _project_context(ws: Workspace) -> ProjectContext:
    meta = ws.meta
    return ProjectContext(
        previous_plan=Plan.model_validate(meta.plan) if meta.plan else None,
        integration_contract=meta.integration_contract,
        file_summaries=meta.file_summaries,
        existing_files=ws.list_files(),
        previous_requests=[r.prompt for r in meta.runs if r.status != "failed"],
    )


def _recursion_limit(max_files: int, max_rounds: int) -> int:
    # planner + architect + finalize + per-round (coder tasks + validator)
    return 10 + (max_files + 2) * (max_rounds + 1) * 2


def run_chef(
    prompt: str,
    *,
    project_id: Optional[str] = None,
    on_event: EventSink,
    cancel_event: Optional[threading.Event] = None,
    max_repair_rounds: Optional[int] = None,
    graph=None,
) -> dict:
    """Run the workflow synchronously. Returns the final RunRecord as a dict."""
    from agent.graph import agent as default_graph

    settings = get_settings()
    prompt = (prompt or "").strip()
    if not prompt:
        raise ChefError("invalid_prompt", "Please describe what you want to build.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ChefError("invalid_prompt", f"The request is too long (max {MAX_PROMPT_CHARS} characters).")

    ws = Workspace.open(project_id) if project_id else Workspace.create()
    mode: Literal["create", "modify"] = "modify" if (project_id and ws.meta.plan) else "create"
    rounds = settings.max_repair_rounds if max_repair_rounds is None else max(0, min(5, max_repair_rounds))
    lock = ws.lock()
    if not lock.acquire(blocking=False):
        raise ChefError("busy", "This project is already being worked on. Wait for the current run to finish.")

    run = RunRecord(run_id=uuid.uuid4().hex[:12], prompt=prompt, mode=mode)
    ws.meta.runs.append(run)
    ws.save()
    cancel_event = cancel_event or threading.Event()
    started = time.perf_counter()
    tokens: dict[str, int] = {}

    def forward(event: dict) -> None:
        if event.get("type") == "llm_call":
            agent = event.get("agent", "unknown")
            tokens[agent] = tokens.get(agent, 0) + event.get("input_tokens", 0) + event.get("output_tokens", 0)
        try:
            on_event(event)
        except Exception:  # a broken client must never break the run
            log.debug("event sink failed", exc_info=True)

    forward({"type": "run_started", "ts": now_ms(), "run_id": run.run_id, "project_id": ws.id,
             "mode": mode, "prompt": prompt, "max_repair_rounds": rounds})

    final_state: dict = {}
    try:
        stream = (graph or default_graph).stream(
            {"user_prompt": prompt, "mode": mode, "context": _project_context(ws), "repair_round": 0},
            config={
                "configurable": {"workspace": ws, "cancel_event": cancel_event, "max_repair_rounds": rounds},
                "recursion_limit": _recursion_limit(settings.max_files, rounds),
            },
            stream_mode=["custom", "updates"],
        )
        for mode_name, chunk in stream:
            if cancel_event.is_set():
                raise RunCancelled()
            if mode_name == "custom":
                forward(chunk)
            elif mode_name == "updates":
                for node, update in (chunk or {}).items():
                    if isinstance(update, dict):
                        final_state.update(update)
                    forward({"type": "node_completed", "ts": now_ms(), "node": node})

        errors = [i for i in final_state.get("issues") or [] if i.severity == "error"]
        run.status = final_state.get("status", "completed")
        run.summary = final_state.get("final_summary", "")
        run.validation_passed = not errors
        run.issues = [i.model_dump() for i in final_state.get("issues") or []]
        run.files_changed = final_state.get("written_files", [])
        run.repair_rounds = final_state.get("repair_round", 0)
    except BaseException as exc:  # noqa: BLE001 - mapped to a safe error below
        err = to_chef_error(exc)
        if isinstance(exc, RunCancelled):
            run.status = "cancelled"
        else:
            run.status = "failed"
            if err.code == "internal_error":
                log.exception("Run %s failed", run.run_id)
            else:
                log.warning("Run %s failed: %s", run.run_id, err.code)
        run.error = err.to_dict()
        forward({"type": "error", "ts": now_ms(), **err.to_dict()})
    finally:
        run.finished_at = utcnow()
        run.elapsed_s = round(time.perf_counter() - started, 1)
        run.tokens = tokens
        # Re-read the meta so we don't overwrite what finalize_node saved.
        ws._meta = None
        meta = ws.meta
        meta.runs = [r for r in meta.runs if r.run_id != run.run_id] + [run]
        if not meta.plan and not ws.list_files():
            meta.name = prompt[:60]
        ws.save()
        lock.release()

    if run.status in ("completed", "completed_with_issues"):
        forward({"type": "run_completed", "ts": now_ms(), "run": run.model_dump(), "project": ws.detail()})
    return run.model_dump()
