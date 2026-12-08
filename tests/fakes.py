"""A scripted stand-in for `agent.llm.structured_call` (offline tests only)."""

from __future__ import annotations

from agent.events import emit
from agent.states import CodeArtifact, Plan, PlannedFile, ReviewReport, TaskPlan, ImplementationTask

GOOD_JS = "export function add(a, b) {\n  return a + b;\n}\n"
BROKEN_JS = "export function add(a, b) {\n  return a + ;\n"
APP_JS = "import { add } from './math.js';\ndocument.getElementById('out').textContent = String(add(2, 3));\n"
HTML = ('<!doctype html><html><head><link rel="stylesheet" href="style.css"></head>'
        '<body><p id="out"></p><script type="module" src="app.js"></script></body></html>\n')
CSS = "body { font-family: sans-serif; }\n"


def make_plan(paths, changed=None) -> Plan:
    return Plan(
        name="Adder", description="Adds numbers", techstack="html, css, js",
        features=["add two numbers"],
        files=[PlannedFile(path=p, purpose=f"{p} purpose") for p in paths],
        changed_files=changed or list(paths), change_summary="build it",
        run_instructions="open index.html", assumptions=[],
    )


class ScriptedLLM:
    """Returns deterministic outputs per agent; records every call."""

    def __init__(self):
        self.calls: list[tuple[str, list]] = []
        self.plan: Plan = make_plan(["math.js", "app.js", "style.css", "index.html"])
        self.code = {"math.js": [BROKEN_JS, GOOD_JS], "app.js": [APP_JS],
                     "style.css": [CSS], "index.html": [HTML], "README.md": ["# Adder\n"]}
        self.review = ReviewReport(passed=True, summary="Looks correct.", issues=[])

    def __call__(self, schema, messages, *, agent, validate=None):
        self.calls.append((agent, messages))
        emit("llm_call", agent=agent, attempt=1, duration_ms=1, input_tokens=10, output_tokens=5)
        if schema is Plan:
            out = self.plan
        elif schema is TaskPlan:
            out = TaskPlan(
                integration_contract="math.js exports add(a,b); app.js writes into #out",
                implementation_steps=[
                    ImplementationTask(id=f"T{i}", filepath=p, action="create", title=f"Write {p}",
                                       task_description="do it", depends_on=["math.js"] if p == "app.js" else [],
                                       acceptance_criteria=["works"])
                    for i, p in enumerate(self.plan.changed_files, start=1)
                ],
            )
        elif schema is CodeArtifact:
            human = messages[-1][1]
            path = next(p for p in self.code if f"→ {p}\n" in human)
            versions = self.code[path]
            content = versions.pop(0) if len(versions) > 1 else versions[0]
            out = CodeArtifact(filepath=path, content=content, summary=f"{path} interface")
        elif schema is ReviewReport:
            out = self.review
        else:  # pragma: no cover
            raise AssertionError(schema)
        if validate:
            assert validate(out) == [], validate(out)
        return out

    def agents_called(self) -> list[str]:
        return [a for a, _ in self.calls]
