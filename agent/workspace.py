"""Per-project file storage.

Each project's generated source lives under
``<CHEF_WORKSPACES_DIR>/<user_id>/<project_id>/files``. Metadata (plan, runs,
summaries) lives in PostgreSQL. Every path that touches disk goes through
``Workspace.resolve``, which rejects absolute paths, traversal, and anything
that escapes ``files/``.
"""

from __future__ import annotations

import io
import re
import shutil
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from agent.config import get_settings
from agent.errors import ChefError

MAX_FILE_BYTES = 512 * 1024
_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build"}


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


def storage_path_for(user_id: uuid.UUID, project_id: uuid.UUID) -> str:
    """Relative storage reference recorded in the database."""
    return f"{user_id.hex}/{project_id.hex}"


class Workspace:
    def __init__(self, storage_path: str, root: Path | None = None):
        if not re.fullmatch(r"[0-9a-f]{32}/[0-9a-f]{32}", storage_path):
            raise ChefError("invalid_project", "Invalid project storage reference.")
        base = (root or get_settings().workspaces_dir).resolve()
        self.root = (base / storage_path).resolve()
        if not self.root.is_relative_to(base):
            raise ChefError("invalid_project", "Invalid project storage reference.")
        self.files_dir = self.root / "files"

    @classmethod
    def for_project(cls, user_id: uuid.UUID, project_id: uuid.UUID, root: Path | None = None) -> "Workspace":
        return cls(storage_path_for(user_id, project_id), root)

    def ensure(self) -> "Workspace":
        self.files_dir.mkdir(parents=True, exist_ok=True)
        return self

    def delete(self) -> None:
        if self.root.exists():
            shutil.rmtree(self.root)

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
            if f.is_file() and not f.is_symlink() and not (set(rel.parts) & _SKIP_DIRS):
                out.append(rel.as_posix())
        return sorted(out)

    def file_entries(self, summaries: dict[str, str] | None = None) -> list[dict]:
        summaries = summaries or {}
        return [
            {"path": p, "size": (self.files_dir / p).stat().st_size, "summary": summaries.get(p, "")}
            for p in self.list_files()
        ]

    def zip_bytes(self, name: str) -> bytes:
        buf = io.BytesIO()
        prefix = re.sub(r"[^A-Za-z0-9_-]+", "-", name).strip("-").lower()[:60] or "project"
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for rel in self.list_files():
                zf.write(self.files_dir / rel, f"{prefix}/{rel}")
        return buf.getvalue()
