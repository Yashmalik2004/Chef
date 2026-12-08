"""System prompts and context builders for the four Chef agents.

Context is assembled deterministically here so each agent receives exactly
what it needs: the plan, the shared integration contract, summaries of the
other files, and the full source of the files it depends on.
"""

from __future__ import annotations

import json

from agent.states import ImplementationTask, Plan, ProjectContext, TaskPlan, ValidationIssue

# Character budgets keep prompts bounded on large projects.
DEPENDENCY_BUDGET = 40_000
REVIEW_BUDGET = 90_000
EXISTING_FILE_BUDGET = 30_000


def _clip(text: str, budget: int) -> str:
    if len(text) <= budget:
        return text
    return text[:budget] + f"\n… [truncated {len(text) - budget} characters]"


# ── Planner ──────────────────────────────────────────────────────────────────
PLANNER_SYSTEM = """You are the PLANNER agent of Chef, a multi-agent AI software engineer.
Your job: turn a natural-language software request into a precise, buildable project plan.
Two more agents depend on you: the ARCHITECT turns your plan into tasks and the CODER writes the files.

Rules:
- Design the smallest complete project that fully satisfies the request. Prefer zero-build,
  dependency-light stacks (plain HTML/CSS/JS, Python stdlib, FastAPI, Flask, Express) unless the
  user asks for something specific. Do not invent features the user did not imply.
- List EVERY file the finished project needs (including README.md, and package.json /
  requirements.txt when dependencies exist). At most {max_files} files.
- Paths are relative POSIX paths ("src/app.js"), no leading "/" and no "..". No binary assets:
  images must be inline SVG, CSS, or omitted.
- Each file's purpose must say what it owns so responsibilities never overlap.
- `run_instructions` must be exact commands that work on a fresh machine.
- Record ambiguities you resolved in `assumptions` instead of asking questions.
{mode_rules}"""

PLANNER_CREATE_RULES = "- This is a NEW project: `changed_files` must contain every planned path."
PLANNER_MODIFY_RULES = """- This is a FOLLOW-UP to an existing project. `files` is the complete updated file list
  (keep existing files unless the request requires removing them).
- `changed_files` must list ONLY the files that need to be created or edited to satisfy the new
  request. Keep it minimal; untouched files stay as they are.
- `change_summary` describes the delta, not the whole project."""


def planner_messages(user_prompt: str, mode: str, context: ProjectContext, max_files: int) -> list[tuple[str, str]]:
    system = PLANNER_SYSTEM.format(
        max_files=max_files,
        mode_rules=PLANNER_MODIFY_RULES if mode == "modify" else PLANNER_CREATE_RULES,
    )
    parts = []
    if mode == "modify" and context.previous_plan:
        parts.append("EXISTING PROJECT PLAN:\n" + context.previous_plan.model_dump_json(indent=1))
        if context.previous_requests:
            parts.append("EARLIER REQUESTS (oldest first):\n" + "\n".join(f"- {r}" for r in context.previous_requests[-6:]))
        if context.file_summaries:
            parts.append("EXISTING FILES AND THEIR INTERFACES:\n" + "\n".join(
                f"- {p}: {s}" for p, s in context.file_summaries.items()))
    parts.append("USER REQUEST:\n" + user_prompt)
    return [("system", system), ("human", "\n\n".join(parts))]


# ── Architect ────────────────────────────────────────────────────────────────
ARCHITECT_SYSTEM = """You are the ARCHITECT agent of Chef, a multi-agent AI software engineer.
You receive the PLANNER's plan and produce (1) an integration contract and (2) ordered implementation
tasks for the CODER, who writes exactly one file per task and only sees the files you list in depends_on.

Integration contract:
- Define every cross-file name precisely: exported functions/classes with signatures, module paths,
  HTTP routes with request/response JSON shapes, DOM element ids and CSS class names referenced from JS,
  localStorage keys, environment variables, and script/link tags in HTML.
- This contract is the single source of truth all files will be checked against.

Tasks:
- Create tasks ONLY for paths in `changed_files`; exactly one task per file unless a file is very large.
- Use action "create" for new files and "modify" for files that already exist.
- Order tasks so a file's dependencies are written before it (e.g. modules before the entry point,
  CSS/JS before the HTML that references them is fine either way, but be consistent).
- `depends_on` lists files whose content the coder must read to integrate correctly (existing files
  or files from earlier tasks). Keep it focused.
- `task_description` is a complete brief: what to implement, names and signatures from the contract,
  edge cases and error handling. No vague instructions such as "implement the logic".
- `acceptance_criteria` are concrete and checkable."""


def architect_messages(plan: Plan, mode: str, context: ProjectContext) -> list[tuple[str, str]]:
    parts = ["PROJECT PLAN:\n" + plan.model_dump_json(indent=1)]
    if mode == "modify":
        parts.append("FILES THAT ALREADY EXIST: " + (", ".join(context.existing_files) or "none"))
        if context.integration_contract:
            parts.append("CURRENT INTEGRATION CONTRACT (extend it, keep it consistent):\n" + context.integration_contract)
        if context.file_summaries:
            parts.append("EXISTING FILE INTERFACES:\n" + "\n".join(f"- {p}: {s}" for p, s in context.file_summaries.items()))
    return [("system", ARCHITECT_SYSTEM), ("human", "\n\n".join(parts))]


# ── Coder ────────────────────────────────────────────────────────────────────
CODER_SYSTEM = """You are the CODER agent of Chef, a multi-agent AI software engineer.
You write ONE complete, production-quality file per task.

Rules:
- Output the ENTIRE file content. Never use placeholders, "TODO", "...", or "rest unchanged".
- Follow the integration contract exactly: same names, signatures, routes, ids and paths.
- Only import/reference files that exist in the plan. Use relative paths that resolve correctly.
- Handle errors and edge cases; keep code readable with brief comments where helpful.
- For UI work, produce a polished, responsive, accessible interface.
- For "modify" tasks, start from the existing content and preserve behaviour you were not asked to change.
- `summary` must describe this file's public interface for the other agents."""


def coder_messages(
    task: ImplementationTask,
    plan: Plan,
    contract: str,
    summaries: dict[str, str],
    dependencies: dict[str, str],
    existing: str | None,
    issues: list[ValidationIssue] | None = None,
) -> list[tuple[str, str]]:
    plan_brief = {
        "name": plan.name,
        "description": plan.description,
        "techstack": plan.techstack,
        "features": plan.features,
        "files": [f"{f.path}: {f.purpose}" for f in plan.files],
    }
    parts = [
        "PROJECT:\n" + json.dumps(plan_brief, indent=1),
        "INTEGRATION CONTRACT:\n" + contract,
    ]
    other = {p: s for p, s in summaries.items() if p != task.filepath}
    if other:
        parts.append("INTERFACES OF FILES ALREADY WRITTEN:\n" + "\n".join(f"- {p}: {s}" for p, s in other.items()))

    remaining = DEPENDENCY_BUDGET
    for path, content in dependencies.items():
        chunk = _clip(content, max(remaining, 2_000))
        remaining -= len(chunk)
        parts.append(f"DEPENDENCY {path}:\n```\n{chunk}\n```")

    if existing is not None:
        parts.append(f"CURRENT CONTENT OF {task.filepath}:\n```\n{_clip(existing, EXISTING_FILE_BUDGET)}\n```")

    parts.append(
        f"TASK {task.id} ({task.action}) → {task.filepath}\n{task.title}\n\n{task.task_description}\n\n"
        "Acceptance criteria:\n" + "\n".join(f"- {c}" for c in task.acceptance_criteria)
    )
    if issues:
        parts.append(
            "REPAIR REQUEST: the VALIDATOR found these problems in this file. Fix all of them while keeping "
            "everything else working:\n" + "\n".join(
                f"- [{i.category}] {i.description} → {i.fix_instruction}" for i in issues)
        )
    return [("system", CODER_SYSTEM), ("human", "\n\n".join(parts))]


# ── Validator ────────────────────────────────────────────────────────────────
VALIDATOR_SYSTEM = """You are the VALIDATOR agent of Chef, a multi-agent AI software engineer.
You review a freshly generated project as a strict senior engineer would before shipping.
Static checks (syntax, missing files, broken relative references) already passed.

Report issues that would actually break the project or fail the user's request:
- integration mismatches between files (names, signatures, routes, payloads, DOM ids, script paths)
- runtime errors (undefined variables, wrong API usage, async misuse, missing dependencies in
  package.json/requirements.txt)
- requested features that are missing or only stubbed
- serious security problems (e.g. injection, secrets in code)
Mark these as "error". Style preferences and optional improvements are "warning" — report at most a few.
Do not invent problems; if the project is correct, return passed=true with an empty or warning-only list.
Each fix_instruction must be specific enough for the coder to apply without further context."""


def validator_messages(user_prompt: str, plan: Plan, task_plan: TaskPlan, files: dict[str, str]) -> list[tuple[str, str]]:
    parts = [
        "USER REQUEST:\n" + user_prompt,
        "PLAN:\n" + plan.model_dump_json(indent=1),
        "INTEGRATION CONTRACT:\n" + task_plan.integration_contract,
    ]
    remaining = REVIEW_BUDGET
    for path, content in files.items():
        chunk = _clip(content, max(min(remaining, 20_000), 1_500))
        remaining -= len(chunk)
        parts.append(f"FILE {path}:\n```\n{chunk}\n```")
    return [("system", VALIDATOR_SYSTEM), ("human", "\n\n".join(parts))]
