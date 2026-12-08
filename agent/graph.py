"""Chef's LangGraph workflow.

    START → planner → architect → coder ⟲ (one task per step)
                                    ↓ queue empty
                                validator ──(blocking issues, rounds left)──→ coder (repair tasks)
                                    ↓ passed / out of rounds
                                finalize → END

Agents collaborate through typed state: the Planner's ``Plan``, the
Architect's ``integration_contract`` and task list, the Coder's per-file
interface summaries, and the Validator's issues, which become repair tasks.
Each node publishes real-time events through ``agent.events.emit``.
"""

from __future__ import annotations

import time
from collections import OrderedDict

from langgraph.graph import END, START, StateGraph

from agent import llm
from agent.checks import run_static_checks
from agent.config import get_settings
from agent.errors import ChefError
from agent.events import check_cancelled, emit, run_context
from agent.prompts import architect_messages, coder_messages, planner_messages, validator_messages
from agent.states import (
    ChefState,
    CodeArtifact,
    ImplementationTask,
    Plan,
    ProjectContext,
    ReviewReport,
    TaskPlan,
    ValidationIssue,
)
from agent.workspace import Workspace, normalise_relpath

AGENTS = ("planner", "architect", "coder", "validator")


def _workspace() -> Workspace:
    ws = run_context("workspace")
    if ws is None:
        raise ChefError("internal_error", "No workspace bound to this run.")
    return ws


def _safe_path(path: str) -> str | None:
    try:
        return normalise_relpath(path)
    except ChefError:
        return None


# ── Planner ──────────────────────────────────────────────────────────────────
def _validate_plan(plan: Plan, mode: str, max_files: int) -> list[str]:
    problems = []
    if not plan.files:
        problems.append("`files` is empty.")
    paths = [f.path for f in plan.files]
    bad = [p for p in paths if _safe_path(p) is None]
    if bad:
        problems.append(f"Unsafe or invalid paths: {bad}. Use relative POSIX paths without '..'.")
    dupes = {p for p in paths if paths.count(p) > 1}
    if dupes:
        problems.append(f"Duplicate paths: {sorted(dupes)}.")
    if len(paths) > max_files:
        problems.append(f"Too many files ({len(paths)}); the limit is {max_files}.")
    unknown = [p for p in plan.changed_files if p not in paths]
    if unknown:
        problems.append(f"`changed_files` contains paths not in `files`: {unknown}.")
    if not plan.changed_files:
        problems.append("`changed_files` is empty; at least one file must be created or modified.")
    if mode == "create" and set(plan.changed_files) != set(paths):
        problems.append("For a new project `changed_files` must contain every path in `files`.")
    return problems


def planner_node(state: ChefState) -> dict:
    check_cancelled()
    started = time.perf_counter()
    mode = state.get("mode", "create")
    context = state.get("context") or ProjectContext()
    settings = get_settings()
    emit("agent_started", agent="planner",
         activity="Analysing the follow-up request against the existing project" if mode == "modify"
         else "Analysing requirements and designing the project")

    plan = llm.structured_call(
        Plan,
        planner_messages(state["user_prompt"], mode, context, settings.max_files),
        agent="planner",
        validate=lambda p: _validate_plan(p, mode, settings.max_files),
    )
    for f in plan.files:
        f.path = normalise_relpath(f.path)
    plan.changed_files = [normalise_relpath(p) for p in plan.changed_files]

    emit("plan_ready", agent="planner", plan=plan.model_dump(),
         duration_ms=int((time.perf_counter() - started) * 1000))
    emit("handoff", source="planner", target="architect",
         message=f"Plan '{plan.name}': {len(plan.changed_files)} file(s) to build, {len(plan.features)} feature(s)")
    return {"plan": plan}


# ── Architect ────────────────────────────────────────────────────────────────
def _validate_tasks(tp: TaskPlan, plan: Plan, existing: set[str]) -> list[str]:
    problems = []
    planned = {f.path for f in plan.files}
    if not tp.implementation_steps:
        problems.append("No implementation tasks were produced.")
    if not tp.integration_contract.strip():
        problems.append("The integration contract is empty.")
    ids = [t.id for t in tp.implementation_steps]
    if len(ids) != len(set(ids)):
        problems.append("Task ids must be unique.")
    for t in tp.implementation_steps:
        p = _safe_path(t.filepath)
        if p is None or p not in planned:
            problems.append(f"Task {t.id} targets '{t.filepath}', which is not a planned file.")
        for d in t.depends_on:
            dp = _safe_path(d)
            if dp is None or (dp not in planned and dp not in existing):
                problems.append(f"Task {t.id} depends on unknown file '{d}'.")
    covered = {_safe_path(t.filepath) for t in tp.implementation_steps}
    missing = [p for p in plan.changed_files if p not in covered]
    if missing:
        problems.append(f"These files to build have no task: {missing}.")
    return problems


def architect_node(state: ChefState) -> dict:
    check_cancelled()
    started = time.perf_counter()
    plan = state["plan"]
    mode = state.get("mode", "create")
    context = state.get("context") or ProjectContext()
    existing = set(_workspace().list_files())
    emit("agent_started", agent="architect", activity="Defining the integration contract and task graph")

    tp = llm.structured_call(
        TaskPlan,
        architect_messages(plan, mode, context),
        agent="architect",
        validate=lambda t: _validate_tasks(t, plan, existing),
    )
    # Deterministic normalisation instead of another model round-trip.
    for t in tp.implementation_steps:
        t.filepath = normalise_relpath(t.filepath)
        t.depends_on = [normalise_relpath(d) for d in t.depends_on if normalise_relpath(d) != t.filepath]
        t.action = "modify" if t.filepath in existing else "create"

    emit("tasks_ready", agent="architect",
         contract=tp.integration_contract,
         tasks=[t.model_dump() for t in tp.implementation_steps],
         duration_ms=int((time.perf_counter() - started) * 1000))
    emit("handoff", source="architect", target="coder",
         message=f"{len(tp.implementation_steps)} task(s) and the integration contract")
    return {"task_plan": tp, "queue": tp.implementation_steps, "cursor": 0}


# ── Coder ────────────────────────────────────────────────────────────────────
def coder_node(state: ChefState) -> dict:
    check_cancelled()
    ws = _workspace()
    queue = state["queue"]
    cursor = state.get("cursor", 0)
    task = queue[cursor]
    repair_issues = (state.get("repair_issues") or {}).get(task.filepath)
    kind = "repair" if repair_issues else "build"
    started = time.perf_counter()
    emit("agent_started", agent="coder",
         activity=f"{'Repairing' if kind == 'repair' else 'Writing'} {task.filepath}")
    emit("task_started", agent="coder", task_id=task.id, filepath=task.filepath, title=task.title,
         index=cursor, total=len(queue), kind=kind)

    summaries = dict(state.get("file_summaries") or {})
    deps: "OrderedDict[str, str]" = OrderedDict()
    for path in task.depends_on:
        content = ws.read_text(path)
        if content is not None:
            deps[path] = content
    existing = ws.read_text(task.filepath)

    def validate(a: CodeArtifact) -> list[str]:
        if not a.content.strip():
            return ["`content` is empty; return the complete file."]
        return []

    artifact = llm.structured_call(
        CodeArtifact,
        coder_messages(task, state["plan"], state["task_plan"].integration_contract,
                       summaries, deps, existing, repair_issues),
        agent="coder",
        validate=validate,
    )
    size = ws.write_text(task.filepath, artifact.content)
    summaries[task.filepath] = artifact.summary.strip()
    written = list(dict.fromkeys([*(state.get("written_files") or []), task.filepath]))

    emit("task_completed", agent="coder", task_id=task.id, filepath=task.filepath, kind=kind,
         bytes=size, lines=artifact.content.count("\n") + 1, summary=artifact.summary.strip(),
         duration_ms=int((time.perf_counter() - started) * 1000))
    if cursor + 1 >= len(queue):
        emit("handoff", source="coder", target="validator",
             message=f"{len(written)} file(s) written; requesting review")
    return {
        "cursor": cursor + 1,
        "file_summaries": summaries,
        "written_files": written,
        "completed_tasks": [*(state.get("completed_tasks") or []), task.id],
    }


def route_after_coder(state: ChefState) -> str:
    return "coder" if state.get("cursor", 0) < len(state.get("queue") or []) else "validator"


# ── Validator ────────────────────────────────────────────────────────────────
def _issue_dicts(issues: list[ValidationIssue]) -> list[dict]:
    return [i.model_dump() for i in issues]


def validator_node(state: ChefState) -> dict:
    check_cancelled()
    ws = _workspace()
    plan: Plan = state["plan"]
    task_plan: TaskPlan = state["task_plan"]
    round_no = state.get("repair_round", 0)
    max_rounds = run_context("max_repair_rounds", get_settings().max_repair_rounds)
    started = time.perf_counter()
    emit("agent_started", agent="validator",
         activity="Running static checks" + (f" (after repair round {round_no})" if round_no else ""))

    static_issues = run_static_checks(ws, plan)
    emit("validation_stage", agent="validator", stage="static", round=round_no,
         passed=not static_issues, issue_count=len(static_issues))

    review: ReviewReport | None = None
    if static_issues:
        # Objective failures: repair them before spending a model call on review.
        issues = static_issues
        summary = f"Static analysis found {len(static_issues)} blocking issue(s)."
    else:
        emit("agent_started", agent="validator", activity="Reviewing cross-file integration and feature coverage")
        files = {p: ws.read_text(p) or "" for p in ws.list_files()}
        review = llm.structured_call(
            ReviewReport,
            validator_messages(state["user_prompt"], plan, task_plan, files),
            agent="validator",
        )
        issues = review.issues
        summary = review.summary

    errors = [i for i in issues if i.severity == "error"]
    passed = not errors
    emit("validation_report", agent="validator", round=round_no, passed=passed, summary=summary,
         stage="static" if static_issues else "review", issues=_issue_dicts(issues),
         duration_ms=int((time.perf_counter() - started) * 1000))

    if passed:
        return {"issues": issues, "review": review, "status": "completed", "repair_issues": {}}

    if round_no >= max_rounds:
        emit("handoff", source="validator", target="finalize",
             message=f"{len(errors)} issue(s) remain after {round_no} repair round(s)")
        return {"issues": issues, "review": review, "status": "completed_with_issues", "repair_issues": {}}

    # Turn blocking issues into repair tasks, one per affected file.
    planned = {f.path: f.purpose for f in plan.files}
    grouped: dict[str, list[ValidationIssue]] = {}
    for issue in errors:
        path = _safe_path(issue.filepath)
        if path and (path in planned or ws.read_text(path) is not None):
            grouped.setdefault(path, []).append(issue)
    if not grouped:
        return {"issues": issues, "review": review, "status": "completed_with_issues", "repair_issues": {}}

    contract_deps = {t.filepath: t.depends_on for t in task_plan.implementation_steps}
    repair_tasks = []
    for n, (path, file_issues) in enumerate(grouped.items(), start=1):
        related = {d for i in file_issues for d in planned if d != path and d in i.description}
        repair_tasks.append(ImplementationTask(
            id=f"R{round_no + 1}.{n}",
            filepath=path,
            action="modify" if ws.read_text(path) is not None else "create",
            title=f"Fix {len(file_issues)} issue(s) in {path}",
            task_description=planned.get(path, "Fix the reported issues."),
            depends_on=sorted(set(contract_deps.get(path, [])) | related),
            acceptance_criteria=[i.fix_instruction for i in file_issues],
        ))
    emit("repair_scheduled", agent="validator", round=round_no + 1,
         tasks=[t.model_dump() for t in repair_tasks])
    emit("handoff", source="validator", target="coder",
         message=f"Repair round {round_no + 1}: {len(repair_tasks)} file(s) to fix")
    return {
        "issues": issues,
        "review": review,
        "queue": repair_tasks,
        "cursor": 0,
        "repair_round": round_no + 1,
        "repair_issues": grouped,
    }


def route_after_validator(state: ChefState) -> str:
    return "finalize" if state.get("status") else "coder"


# ── Finalize ─────────────────────────────────────────────────────────────────
def finalize_node(state: ChefState) -> dict:
    ws = _workspace()
    plan: Plan = state["plan"]
    task_plan: TaskPlan = state["task_plan"]
    meta = ws.meta
    present = set(ws.list_files())
    summaries = {**meta.file_summaries, **(state.get("file_summaries") or {})}
    meta.name = plan.name
    meta.description = plan.description
    meta.techstack = plan.techstack
    meta.plan = plan.model_dump()
    meta.integration_contract = task_plan.integration_contract
    meta.file_summaries = {p: s for p, s in summaries.items() if p in present}
    ws.save()

    errors = [i for i in state.get("issues") or [] if i.severity == "error"]
    written = state.get("written_files") or []
    rounds = state.get("repair_round", 0)
    if not errors:
        verdict = "It passed validation" + (f" after {rounds} repair round{'s' if rounds > 1 else ''}." if rounds else " on the first pass.")
    else:
        verdict = f"{len(errors)} issue{'s' if len(errors) > 1 else ''} still need attention."
    action = "Updated" if state.get("mode") == "modify" else "Built"
    summary = f"{action} {plan.name}: {len(written)} file{'s' if len(written) != 1 else ''} written. {verdict}"
    return {"final_summary": summary}


def build_graph():
    graph = StateGraph(ChefState)
    graph.add_node("planner", planner_node)
    graph.add_node("architect", architect_node)
    graph.add_node("coder", coder_node)
    graph.add_node("validator", validator_node)
    graph.add_node("finalize", finalize_node)

    graph.add_edge(START, "planner")
    graph.add_edge("planner", "architect")
    graph.add_edge("architect", "coder")
    graph.add_conditional_edges("coder", route_after_coder, {"coder": "coder", "validator": "validator"})
    graph.add_conditional_edges("validator", route_after_validator, {"coder": "coder", "finalize": "finalize"})
    graph.add_edge("finalize", END)
    return graph.compile()


agent = build_graph()
