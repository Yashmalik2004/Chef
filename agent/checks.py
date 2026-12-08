"""Deterministic static checks run by the Validator before any LLM review.

They are cheap, objective, and catch the most common multi-file failures:
missing/empty planned files, syntax errors, broken local references between
files. Generated code is only parsed, never executed. ``node --check`` is
invoked with an argument list (no shell) and a timeout, and only parses.
"""

from __future__ import annotations

import ast
import json
import posixpath
import re
import shutil
import subprocess
from functools import lru_cache

from agent.states import Plan, ValidationIssue
from agent.workspace import Workspace

_JS_EXT = (".js", ".mjs", ".cjs")
_JS_RESOLVE_EXT = ("", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".json", "/index.js", "/index.ts", "/index.jsx", "/index.tsx")
_HTML_REF = re.compile(r"""<(?:script|link|img|source|audio|video)\b[^>]*?\s(?:src|href)\s*=\s*["']([^"'#?]+)""", re.I)
_JS_IMPORT = re.compile(r"""(?:import\s[^'"]*?from\s*|import\s*\(\s*|import\s+|require\s*\(\s*)["'](\.{1,2}/[^"']+)["']""")
_CSS_IMPORT = re.compile(r"""@import\s+(?:url\()?\s*["']([^"']+)["']""")


def _issue(path: str, category: str, description: str, fix: str) -> ValidationIssue:
    return ValidationIssue(filepath=path, severity="error", category=category, description=description, fix_instruction=fix)


def _is_external(ref: str) -> bool:
    return bool(re.match(r"^(?:[a-z][a-z0-9+.-]*:|//|data:|#|\{\{|\$\{)", ref, re.I))


@lru_cache(maxsize=1)
def _node_binary() -> str | None:
    return shutil.which("node")


_ESM_SYNTAX = re.compile(r"^\s*(?:import\s|import\{|export\s|export\{)", re.M)


def _node_syntax_error(rel: str, content: str) -> str | None:
    """Parse JS with ``node --check`` via stdin (explicit module type; nothing is executed).

    The source is piped rather than passed as a path because Node's automatic
    module detection can silently accept ESM files that contain syntax errors.
    """
    node = _node_binary()
    if not node:
        return None
    if rel.endswith(".mjs") or (not rel.endswith(".cjs") and _ESM_SYNTAX.search(content)):
        input_type = "module"
    else:
        input_type = "commonjs"
    try:
        proc = subprocess.run([node, "--check", f"--input-type={input_type}"], input=content,
                              capture_output=True, text=True, encoding="utf-8", timeout=15)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode == 0:
        return None
    lines = [ln for ln in proc.stderr.splitlines() if ln.strip()]
    location = next((ln for ln in lines if ln.startswith("[stdin]:")), "")
    msg = next((ln for ln in lines if "Error" in ln), lines[-1] if lines else "syntax error")
    line_no = location.split(":")[1] if location.count(":") >= 1 else "?"
    return f"line {line_no}: {msg}"[:300]


def _resolve_relative(base_file: str, ref: str, existing: set[str], exts=("",)) -> bool:
    joined = posixpath.normpath(posixpath.join(posixpath.dirname(base_file), ref))
    return any(joined + ext in existing for ext in exts)


def run_static_checks(ws: Workspace, plan: Plan, only: set[str] | None = None) -> list[ValidationIssue]:
    """Return blocking issues. ``only`` limits per-file checks to the given paths."""
    issues: list[ValidationIssue] = []
    existing = set(ws.list_files())

    for pf in plan.files:
        if pf.path not in existing:
            issues.append(_issue(pf.path, "missing-file", "Planned file was never written.",
                                 f"Create {pf.path}: {pf.purpose}"))

    for rel in sorted(existing):
        if only is not None and rel not in only:
            continue
        content = ws.read_text(rel) or ""
        lower = rel.lower()
        if not content.strip():
            issues.append(_issue(rel, "empty-file", "File is empty.", "Write the complete implementation."))
            continue

        if lower.endswith(".py"):
            try:
                ast.parse(content, filename=rel)
            except SyntaxError as e:
                issues.append(_issue(rel, "syntax", f"Python syntax error at line {e.lineno}: {e.msg}",
                                     f"Fix the syntax error on line {e.lineno}."))
        elif lower.endswith(".json"):
            try:
                json.loads(content)
            except json.JSONDecodeError as e:
                issues.append(_issue(rel, "syntax", f"Invalid JSON at line {e.lineno}: {e.msg}",
                                     "Rewrite the file as strictly valid JSON (no comments, no trailing commas)."))
        elif lower.endswith(_JS_EXT):
            err = _node_syntax_error(rel, content)
            if err:
                issues.append(_issue(rel, "syntax", f"JavaScript syntax error: {err}", "Fix the JavaScript syntax error."))
        elif lower.endswith(".css"):
            stripped = re.sub(r"/\*.*?\*/", "", content, flags=re.S)
            if stripped.count("{") != stripped.count("}"):
                issues.append(_issue(rel, "syntax", "Unbalanced braces in CSS.", "Balance every '{' with a '}'."))

        # Cross-file references.
        if lower.endswith((".html", ".htm")):
            for ref in _HTML_REF.findall(content):
                ref = ref.strip()
                if ref and not _is_external(ref) and not ref.startswith("/"):
                    if not _resolve_relative(rel, ref, existing):
                        issues.append(_issue(rel, "integration", f"References '{ref}' which does not exist in the project.",
                                             f"Either create '{ref}' or change the reference to an existing file."))
        if lower.endswith(_JS_EXT + (".jsx", ".ts", ".tsx")):
            for ref in _JS_IMPORT.findall(content):
                if not _resolve_relative(rel, ref, existing, _JS_RESOLVE_EXT):
                    issues.append(_issue(rel, "integration", f"Imports '{ref}' which does not exist in the project.",
                                         f"Fix the import path or implement the missing module '{ref}'."))
        if lower.endswith(".css"):
            for ref in _CSS_IMPORT.findall(content):
                if not _is_external(ref) and not _resolve_relative(rel, ref, existing):
                    issues.append(_issue(rel, "integration", f"@import '{ref}' does not exist.", "Fix or remove the @import."))
        if lower.endswith(".py"):
            issues.extend(_python_relative_imports(rel, content, existing))

    return issues


def _python_relative_imports(rel: str, content: str, existing: set[str]) -> list[ValidationIssue]:
    try:
        tree = ast.parse(content)
    except SyntaxError:
        return []
    out = []
    pkg = posixpath.dirname(rel)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level and node.level > 0:
            base = pkg
            for _ in range(node.level - 1):
                base = posixpath.dirname(base)
            mod = (node.module or "").replace(".", "/")
            target = posixpath.join(base, mod) if mod else base
            candidates = {target + ".py", posixpath.join(target, "__init__.py")}
            if mod and not candidates & existing:
                # `from . import x` where x is a module is also valid.
                out.append(_issue(rel, "integration",
                                  f"Relative import '{'.' * node.level}{node.module or ''}' cannot be resolved.",
                                  "Fix the import or create the missing module."))
    return out
