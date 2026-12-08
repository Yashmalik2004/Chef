"""Executes one Chef workflow run and streams its events.

Pure execution: the caller supplies the workspace, the project context and
the credential, and receives a ``RunOutcome``. Persistence, ownership and
credential selection belong to the service layer (``app.runs``).

The graph is consumed with ``stream_mode=["custom", "updates"]``:
* ``custom``  – domain events published by the nodes (agent_started, task_completed, …)
* ``updates`` – LangGraph's notification that a node finished → ``node_completed``.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

from agent.config import get_settings
from agent.errors import ChefError, RunCancelled, to_chef_error
from agent.events import now_ms
from agent.llm import Credential, build_chat_model
from agent.states import Plan, ProjectContext, ValidationIssue
from agent.workspace import Workspace

log = logging.getLogger("chef.runner")

EventSink = Callable[[dict], None]
MAX_PROMPT_CHARS = 6000
RunStatus = Literal["completed", "completed_with_issues", "failed", "cancelled"]


@dataclass
class RunOutcome:
    status: RunStatus
    summary: str = ""
    plan: Optional[Plan] = None
    integration_contract: str = ""
    file_summaries: dict[str, str] = field(default_factory=dict)
    files_changed: list[str] = field(default_factory=list)
    issues: list[ValidationIssue] = field(default_factory=list)
    repair_rounds: int = 0
    error: Optional[ChefError] = None
    elapsed_s: float = 0.0

    @property
    def validation_passed(self) -> Optional[bool]:
        if self.status not in ("completed", "completed_with_issues"):
            return None
        return not any(i.severity == "error" for i in self.issues)


def validate_prompt(prompt: str) -> str:
    prompt = (prompt or "").strip()
    if not prompt:
        raise ChefError("invalid_prompt", "Please describe what you want to build.")
    if len(prompt) > MAX_PROMPT_CHARS:
        raise ChefError("invalid_prompt", f"The request is too long (max {MAX_PROMPT_CHARS} characters).")
    return prompt


def _recursion_limit(max_files: int, max_rounds: int) -> int:
    # planner + architect + finalize + per-round (coder tasks + validator)
    return 10 + (max_files + 2) * (max_rounds + 1) * 2


def run_chef(
    prompt: str,
    *,
    workspace: Workspace,
    credential: Credential,
    on_event: EventSink,
    context: Optional[ProjectContext] = None,
    mode: Literal["create", "modify"] = "create",
    cancel_event: Optional[threading.Event] = None,
    max_repair_rounds: Optional[int] = None,
    graph=None,
) -> RunOutcome:
    """Run the workflow synchronously and return its outcome. Never raises for run failures."""
    from agent.graph import agent as default_graph

    settings = get_settings()
    prompt = validate_prompt(prompt)
    rounds = settings.max_repair_rounds if max_repair_rounds is None else max(0, min(5, max_repair_rounds))
    cancel_event = cancel_event or threading.Event()
    started = time.perf_counter()
    workspace.ensure()

    def forward(event: dict) -> None:
        try:
            on_event(event)
        except Exception:  # a broken sink must never break the run
            log.debug("event sink failed", exc_info=True)

    final_state: dict = {}
    try:
        stream = (graph or default_graph).stream(
            {"user_prompt": prompt, "mode": mode, "context": context or ProjectContext(), "repair_round": 0},
            config={
                "configurable": {
                    "workspace": workspace,
                    "cancel_event": cancel_event,
                    "max_repair_rounds": rounds,
                    "chat_model": build_chat_model(credential),
                },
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

        task_plan = final_state.get("task_plan")
        return RunOutcome(
            status=final_state.get("status", "completed"),
            summary=final_state.get("final_summary", ""),
            plan=final_state.get("plan"),
            integration_contract=task_plan.integration_contract if task_plan else "",
            file_summaries=final_state.get("file_summaries", {}),
            files_changed=final_state.get("written_files", []),
            issues=final_state.get("issues") or [],
            repair_rounds=final_state.get("repair_round", 0),
            elapsed_s=round(time.perf_counter() - started, 1),
        )
    except BaseException as exc:  # noqa: BLE001 - mapped to a safe error below
        err = to_chef_error(exc)
        if isinstance(exc, RunCancelled):
            status: RunStatus = "cancelled"
        else:
            status = "failed"
            if err.code == "internal_error":
                log.exception("Run failed")
            else:
                log.warning("Run failed: %s", err.code)
        forward({"type": "error", "ts": now_ms(), **err.to_dict()})
        return RunOutcome(
            status=status,
            plan=final_state.get("plan"),
            files_changed=final_state.get("written_files", []),
            file_summaries=final_state.get("file_summaries", {}),
            error=err,
            elapsed_s=round(time.perf_counter() - started, 1),
        )
