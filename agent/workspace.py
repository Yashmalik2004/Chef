"""Isolated, persistent project workspaces.

Layout::

    workspaces/<project_id>/project.json   metadata, plan, run history
    workspaces/<project_id>/files/...      the generated source tree

Every path that touches disk goes through ``Workspace.resolve`` which rejects
absolute paths, traversal and anything that escapes ``files/``.
"""

from __future__ import annotations

import io
import json
import re
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Literal, Optional

from pydantic import BaseModel, Field

from agent.config import get_settings
from agent.errors import ChefError

PROJECT_ID_RE = re.compile(r"^[a-f0-9]{12}$")
MAX_FILE_BYTES = 512 * 1024
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build"}


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunRecord(BaseModel):
    run_id: str
    prompt: str
    mode: Literal["create", "modify"]
    status: Literal["running", "completed", "completed_with_issues", "failed", "cancelled"] = "running"
    started_at: str = Field(default_factory=utcnow)
    finished_at: Optional[str] = None
    elapsed_s: Optional[float] = None
    files_changed: list[str] = Field(default_factory=list)
    repair_rounds: int = 0
    validation_passed: Optional[bool] = None
    issues: list[dict] = Field(default_factory=list)
    summary: str = ""
    error: Optional[dict] = None
    tokens: dict[str, int] = Field(default_factory=dict)


class ProjectMeta(BaseModel):
    id: str
    name: str = "Untitled project"
    description: str = ""
    techstack: str = ""
    created_at: str = Field(default_factory=utcnow)
    updated_at: str = Field(default_factory=utcnow)
    plan: Optional[dict] = None
    integration_contract: str = ""
    file_summaries: dict[str, str] = Field(default_factory=dict)
    runs: list[RunRecord] = Field(default_factory=list)

    def card(self) -> dict:
        last = self.runs[-1] if self.runs else None
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "techstack": self.techstack,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "run_count": len(self.runs),
            "file_count": len(self.file_summaries),
            "last_status": last.status if last else None,
        }


def normalise_relpath(path: str) -> str:
    """Validate and normalise a project-relative path. Raises ChefError if unsafe."""
    if not isinstance(path, str) or not path.strip() or "\x00" in path:
        raise ChefError("invalid_path", "Empty or invalid file path.")
    cleaned = path.strip().replace("\\", "/")
    while cleaned.startswith("./"):
        cleaned = cleaned[2:]
    pure = PurePosixPath(cleaned)
    if pure.is_absolute() or re.match(r"^[A-Za-z]:", cleaned) or any(p in ("..", "") for p in pure.parts):
        raise ChefError("invalid_path", f"Unsafe file path: {path!r}")
    if len(cleaned) > 200:
        raise ChefError("invalid_path", "File path too long.")
    return str(pure)


class Workspace:
    _locks: dict[str, threading.Lock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, project_id: str, root: Path | None = None):
        if not PROJECT_ID_RE.match(project_id):
            raise ChefError("invalid_project", "Invalid project id.")
        base = (root or get_settings().workspaces_dir).resolve()
        self.id = project_id
        self.root = base / project_id
        self.files_dir = self.root / "files"
        self.meta_path = self.root / "project.json"
        self._meta: ProjectMeta | None = None

    # ── lifecycle ────────────────────────────────────────────────────────────
    @classmethod
    def create(cls, root: Path | None = None) -> "Workspace":
        ws = cls(uuid.uuid4().hex[:12], root)
        ws.files_dir.mkdir(parents=True, exist_ok=False)
        ws._meta = ProjectMeta(id=ws.id)
        ws.save()
        return ws

    @classmethod
    def open(cls, project_id: str, root: Path | None = None) -> "Workspace":
        ws = cls(project_id, root)
        if not ws.meta_path.is_file():
            raise ChefError("not_found", "Project not found.")
        return ws

    @classmethod
    def list_all(cls, root: Path | None = None) -> list[ProjectMeta]:
        base = (root or get_settings().workspaces_dir)
        if not base.is_dir():
            return []
        metas = []
        for child in base.iterdir():
            if child.is_dir() and PROJECT_ID_RE.match(child.name) and (child / "project.json").is_file():
                try:
                    metas.append(cls(child.name, root).meta)
                except Exception:
                    continue
        return sorted(metas, key=lambda m: m.updated_at, reverse=True)

    def lock(self) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(self.id, threading.Lock())

    def delete(self) -> None:
        import shutil
        shutil.rmtree(self.root, ignore_errors=False)

    # ── metadata ─────────────────────────────────────────────────────────────
    @property
    def meta(self) -> ProjectMeta:
        if self._meta is None:
            self._meta = ProjectMeta.model_validate_json(self.meta_path.read_text(encoding="utf-8"))
        return self._meta

    def save(self) -> None:
        self.meta.updated_at = utcnow()
        tmp = self.meta_path.with_suffix(".tmp")
        tmp.write_text(self.meta.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(self.meta_path)

    # ── files ────────────────────────────────────────────────────────────────
    def resolve(self, relpath: str) -> Path:
        rel = normalise_relpath(relpath)
        target = (self.files_dir / rel).resolve()
        if not target.is_relative_to(self.files_dir.resolve()):
            raise ChefError("invalid_path", f"Path escapes the workspace: {relpath!r}")
        return target

    def write_text(self, relpath: str, content: str) -> int:
        data = content.encode("utf-8")
        if len(data) > MAX_FILE_BYTES:
            raise ChefError("file_too_large", f"{relpath} exceeds {MAX_FILE_BYTES // 1024} KB.")
        target = self.resolve(relpath)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return len(data)

    def read_text(self, relpath: str) -> str | None:
        target = self.resolve(relpath)
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")

    def list_files(self) -> list[str]:
        if not self.files_dir.is_dir():
            return []
        out = []
        for f in self.files_dir.rglob("*"):
            rel = f.relative_to(self.files_dir)
            if f.is_file() and not (set(rel.parts) & _SKIP_DIRS):
                out.append(rel.as_posix())
        return sorted(out)

    def file_entries(self) -> list[dict]:
        return [
            {"path": p, "size": (self.files_dir / p).stat().st_size, "summary": self.meta.file_summaries.get(p, "")}
            for p in self.list_files()
        ]

    def zip_bytes(self) -> bytes:
        buf = io.BytesIO()
        prefix = re.sub(r"[^A-Za-z0-9_-]+", "-", self.meta.name).strip("-").lower() or self.id
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel in self.list_files():
                zf.write(self.files_dir / rel, f"{prefix}/{rel}")
        return buf.getvalue()

    def detail(self) -> dict:
        data = json.loads(self.meta.model_dump_json())
        data["files"] = self.file_entries()
        data["path"] = str(self.files_dir)
        return data
