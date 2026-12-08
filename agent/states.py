"""Typed data contracts shared by the agents.

The ``*`` models without defaults are sent to OpenAI as strict JSON schemas,
so every field is required there. ``ChefState`` is the LangGraph state.
"""

from __future__ import annotations

from typing import Literal, Optional, TypedDict

from pydantic import BaseModel, Field


# ── Planner ──────────────────────────────────────────────────────────────────
class PlannedFile(BaseModel):
    path: str = Field(description="Relative POSIX path of the file, e.g. 'src/app.js'. No leading slash, no '..'.")
    purpose: str = Field(description="What this file is responsible for, in one or two sentences.")


class Plan(BaseModel):
    name: str = Field(description="Short, human-friendly project name.")
    description: str = Field(description="One-sentence description of what the software does.")
    techstack: str = Field(description="Languages, frameworks and libraries, comma separated.")
    features: list[str] = Field(description="Concrete user-facing features.")
    files: list[PlannedFile] = Field(description="Every file of the finished project (complete list, not a delta).")
    changed_files: list[str] = Field(
        description="Paths (from `files`) that must be created or modified in THIS run. "
                    "For a new project this is every file."
    )
    change_summary: str = Field(description="What this run will build or change, in one or two sentences.")
    run_instructions: str = Field(description="Exact steps or commands a user runs to start the project.")
    assumptions: list[str] = Field(description="Reasonable assumptions made where the request was ambiguous.")


# ── Architect ────────────────────────────────────────────────────────────────
class ImplementationTask(BaseModel):
    id: str = Field(description="Stable task id such as 'T1', 'T2'.")
    filepath: str = Field(description="The single file this task writes. Must be one of the planned files.")
    action: Literal["create", "modify"] = Field(description="'create' for new files, 'modify' for existing ones.")
    title: str = Field(description="Short imperative title, e.g. 'Implement todo storage module'.")
    task_description: str = Field(
        description="Precise implementation brief: functions/classes/components with signatures, "
                    "DOM ids, routes, data shapes and how this file integrates with the others."
    )
    depends_on: list[str] = Field(description="Paths of files whose contents the coder must see to implement this task.")
    acceptance_criteria: list[str] = Field(description="Checkable statements that must hold when the task is done.")


class TaskPlan(BaseModel):
    integration_contract: str = Field(
        description="The shared contract every file must honour: module exports, function signatures, "
                    "API routes and payloads, DOM ids/classes, storage keys, naming conventions."
    )
    implementation_steps: list[ImplementationTask] = Field(description="Tasks in dependency order.")


# ── Coder ────────────────────────────────────────────────────────────────────
class CodeArtifact(BaseModel):
    filepath: str = Field(description="The path that was implemented. Must equal the task's filepath.")
    content: str = Field(description="The COMPLETE file content. Never partial, never placeholders.")
    summary: str = Field(
        description="Public interface of the file for other agents: exported names with signatures, "
                    "routes, DOM ids, or other integration points. Max ~6 lines."
    )


# ── Validator ────────────────────────────────────────────────────────────────
class ValidationIssue(BaseModel):
    filepath: str = Field(description="File containing the problem.")
    severity: Literal["error", "warning"] = Field(
        description="'error' when the project would crash, fail to start, or miss a requested feature; else 'warning'."
    )
    category: str = Field(description="e.g. syntax, integration, missing-feature, runtime, security, quality.")
    description: str = Field(description="What is wrong, concretely.")
    fix_instruction: str = Field(description="Precise instruction the coder can follow to fix it.")


class ReviewReport(BaseModel):
    passed: bool = Field(description="True only if there are no 'error' severity issues.")
    summary: str = Field(description="Two-sentence verdict on the project's quality and completeness.")
    issues: list[ValidationIssue] = Field(description="Every issue found; empty if none.")


# ── Graph state ──────────────────────────────────────────────────────────────
class ProjectContext(BaseModel):
    """What the agents know about an existing project when handling a follow-up."""

    previous_plan: Optional[Plan] = None
    integration_contract: str = ""
    file_summaries: dict[str, str] = Field(default_factory=dict)
    existing_files: list[str] = Field(default_factory=list)
    previous_requests: list[str] = Field(default_factory=list)


class ChefState(TypedDict, total=False):
    user_prompt: str
    mode: Literal["create", "modify"]
    context: ProjectContext
    plan: Plan
    task_plan: TaskPlan
    queue: list[ImplementationTask]
    cursor: int
    completed_tasks: list[str]
    file_summaries: dict[str, str]
    written_files: list[str]
    issues: list[ValidationIssue]
    repair_issues: dict[str, list[ValidationIssue]]
    review: Optional[ReviewReport]
    repair_round: int
    llm_reviewed: bool
    status: str
    final_summary: str
