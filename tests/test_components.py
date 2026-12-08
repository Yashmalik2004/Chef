"""Unit tests: path safety, static checks, plan validation, LLM retry logic, error sanitising."""

import openai
import pytest
from langchain_core.messages import AIMessage

from agent.checks import run_static_checks
from agent.errors import ChefError, redact, to_chef_error
from agent.graph import _validate_plan
from agent.workspace import Workspace, normalise_relpath
from tests.fakes import make_plan


@pytest.mark.parametrize("bad", ["../x", "/etc/passwd", "C:/Windows/x", "a/../../b", "", "a\x00b", "..\\x"])
def test_unsafe_paths_rejected(bad):
    with pytest.raises(ChefError):
        normalise_relpath(bad)


def test_paths_normalised():
    assert normalise_relpath("./src\\app.js") == "src/app.js"


def test_workspace_isolation():
    import uuid
    owner = uuid.uuid4()
    a, b = Workspace.for_project(owner, uuid.uuid4()).ensure(), Workspace.for_project(uuid.uuid4(), uuid.uuid4()).ensure()
    a.write_text("index.html", "A")
    assert b.read_text("index.html") is None
    with pytest.raises(ChefError):
        a.write_text("../../" + b.root.parent.name + "/" + b.root.name + "/files/index.html", "pwned")
    with pytest.raises(ChefError):
        Workspace("../../etc/passwd")


def test_static_checks_find_real_problems():
    import uuid
    ws = Workspace.for_project(uuid.uuid4(), uuid.uuid4())
    ws.write_text("index.html", '<script src="missing.js"></script><link href="https://cdn.x/a.css">')
    ws.write_text("app.js", "import x from './nope.js';\nconst a = ;\n")
    ws.write_text("main.py", "def f(:\n  pass\n")
    ws.write_text("data.json", "{bad json}")
    ws.write_text("pkg/mod.py", "from .missing import thing\n")
    plan = make_plan(["index.html", "app.js", "main.py", "data.json", "pkg/mod.py", "never_written.css"])
    issues = run_static_checks(ws, plan)
    found = {(i.filepath, i.category) for i in issues}
    assert ("index.html", "integration") in found
    assert ("app.js", "integration") in found
    assert ("app.js", "syntax") in found   # via `node --check`, if node is installed
    assert ("main.py", "syntax") in found
    assert ("data.json", "syntax") in found
    assert ("pkg/mod.py", "integration") in found
    assert ("never_written.css", "missing-file") in found
    assert not any("cdn.x" in i.description for i in issues)


def test_plan_validation_feedback():
    plan = make_plan(["a.js", "../evil.js", "a.js"], changed=["a.js", "ghost.js"])
    problems = " ".join(_validate_plan(plan, "create", 25))
    assert "Unsafe" in problems and "Duplicate" in problems and "ghost.js" in problems


def _rate_limit():
    import httpx
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return openai.RateLimitError("slow down", response=httpx.Response(429, request=req), body={"code": "rate_limit"})


class FakeRunnable:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.seen = []

    def invoke(self, messages):
        self.seen.append(messages)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


class FakeModel:
    def __init__(self, runnable):
        self.runnable = runnable

    def with_structured_output(self, schema, **kw):
        assert kw["method"] == "json_schema" and kw["include_raw"] is True
        return self.runnable


def test_structured_call_retries_transient_and_reprompts_on_invalid(monkeypatch):
    from agent import llm
    from agent.states import ReviewReport

    monkeypatch.setattr("agent.llm.wait_exponential_jitter", lambda **k: (lambda state: 0))
    good = ReviewReport(passed=True, summary="ok", issues=[])
    bad = ReviewReport(passed=False, summary="", issues=[])
    runnable = FakeRunnable([
        _rate_limit(),
        {"raw": AIMessage(content="{oops"), "parsed": None, "parsing_error": ValueError("x")},
        {"raw": AIMessage(content='{"passed":false}'), "parsed": bad, "parsing_error": None},
        {"raw": AIMessage(content="{}", usage_metadata={"input_tokens": 3, "output_tokens": 2, "total_tokens": 5}),
         "parsed": good, "parsing_error": None},
    ])
    monkeypatch.setattr(llm, "get_chat_model", lambda: FakeModel(runnable))
    monkeypatch.setenv("CHEF_STRUCTURED_ATTEMPTS", "3")
    from agent import config
    config.get_settings.cache_clear()

    out = llm.structured_call(ReviewReport, [("human", "review")], agent="validator",
                              validate=lambda r: [] if r.summary else ["summary is empty"])
    assert out is good
    # Feedback is appended so the model can correct itself.
    assert "summary is empty" in runnable.seen[-1][-1].content


def test_structured_call_gives_up_cleanly(monkeypatch):
    from agent import llm
    from agent.states import ReviewReport
    runnable = FakeRunnable([{"raw": AIMessage(content="x"), "parsed": None, "parsing_error": ValueError()}] * 3)
    monkeypatch.setattr(llm, "get_chat_model", lambda: FakeModel(runnable))
    with pytest.raises(ChefError) as exc:
        llm.structured_call(ReviewReport, [("human", "x")], agent="validator")
    assert exc.value.code == "invalid_output"


def test_error_mapping_and_redaction():
    assert to_chef_error(_rate_limit()).code == "rate_limited"
    assert to_chef_error(RuntimeError("secret internals")).message.startswith("An unexpected")
    assert "sk-" not in redact("key is sk-abcdefghijklmnop1234 ok")
    assert "[redacted]" in redact("Authorization: Bearer abc")
