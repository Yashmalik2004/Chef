"""End-to-end LangGraph workflow tests with the scripted fake LLM."""

import threading

from agent.runner import run_chef
from agent.workspace import Workspace
from tests.fakes import GOOD_JS, make_plan


def collect():
    events = []
    return events, events.append


def test_create_run_with_validation_and_repair(fake_llm):
    events, sink = collect()
    run = run_chef("Build an adder web page", on_event=sink)

    assert run["status"] == "completed"
    assert run["validation_passed"] is True
    assert run["repair_rounds"] == 1  # broken math.js was caught by static checks and repaired

    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "run_completed"
    # Real agent ordering, including the repair loop back to the coder.
    started = [e["agent"] for e in events if e["type"] == "agent_started"]
    assert started[:2] == ["planner", "architect"]
    assert "validator" in started
    repair = next(e for e in events if e["type"] == "repair_scheduled")
    assert [t["filepath"] for t in repair["tasks"]] == ["math.js"]
    reports = [e for e in events if e["type"] == "validation_report"]
    assert reports[0]["passed"] is False and reports[0]["stage"] == "static"
    assert reports[-1]["passed"] is True and reports[-1]["stage"] == "review"
    handoffs = [(e["source"], e["target"]) for e in events if e["type"] == "handoff"]
    assert ("planner", "architect") in handoffs and ("validator", "coder") in handoffs
    # LangGraph's own node-completion notifications are forwarded.
    assert {e["node"] for e in events if e["type"] == "node_completed"} >= {"planner", "architect", "coder", "validator", "finalize"}

    # The LLM review only ran once: the static failure round skipped it.
    assert fake_llm.agents_called().count("validator") == 1

    ws = Workspace.open(events[0]["project_id"])
    assert ws.read_text("math.js") == GOOD_JS
    assert set(ws.list_files()) == {"math.js", "app.js", "style.css", "index.html"}
    assert ws.meta.name == "Adder" and ws.meta.plan and ws.meta.integration_contract
    assert ws.meta.runs[-1].tokens["planner"] == 15


def test_coder_receives_dependency_context(fake_llm):
    run_chef("Build an adder web page", on_event=lambda e: None)
    app_call = next(m for a, m in fake_llm.calls if a == "coder" and "→ app.js" in m[-1][1])
    human = app_call[-1][1]
    assert "DEPENDENCY math.js" in human
    assert "INTEGRATION CONTRACT" in human
    assert "math.js: math.js interface" in human  # summaries of earlier files are shared


def test_follow_up_modifies_only_changed_files(fake_llm):
    events, sink = collect()
    run_chef("Build an adder web page", on_event=sink)
    project_id = events[0]["project_id"]

    fake_llm.plan = make_plan(["math.js", "app.js", "style.css", "index.html", "README.md"],
                              changed=["README.md"])
    events2, sink2 = collect()
    run = run_chef("Add a README", project_id=project_id, on_event=sink2)

    assert events2[0]["mode"] == "modify"
    assert run["files_changed"] == ["README.md"]
    planner_prompt = [m for a, m in fake_llm.calls if a == "planner"][-1][-1][1]
    assert "EXISTING PROJECT PLAN" in planner_prompt and "Build an adder web page" in planner_prompt
    ws = Workspace.open(project_id)
    assert len(ws.meta.runs) == 2 and "README.md" in ws.list_files()


def test_unrepairable_issues_stop_after_max_rounds(fake_llm, monkeypatch):
    fake_llm.code["math.js"] = ["export function add( {\n"]  # always broken
    events, sink = collect()
    run = run_chef("Build an adder web page", on_event=sink, max_repair_rounds=1)
    assert run["status"] == "completed_with_issues"
    assert run["repair_rounds"] == 1
    assert run["validation_passed"] is False


def test_cancellation(fake_llm):
    cancel = threading.Event()

    def sink(e):
        if e["type"] == "plan_ready":
            cancel.set()

    run = run_chef("Build an adder web page", on_event=sink, cancel_event=cancel)
    assert run["status"] == "cancelled"
    assert run["error"]["code"] == "cancelled"


def test_missing_api_key_is_reported_safely(monkeypatch):
    monkeypatch.delenv("OPENAI_API", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from agent import config, llm
    monkeypatch.setattr(config, "load_dotenv", lambda *a, **k: None)
    config.get_settings.cache_clear(); llm.get_chat_model.cache_clear()
    events, sink = collect()
    run = run_chef("Build something", on_event=sink)
    assert run["status"] == "failed"
    err = next(e for e in events if e["type"] == "error")
    assert err["code"] == "missing_api_key" and "Traceback" not in err["message"]


def test_busy_project_rejected(fake_llm):
    import pytest
    from agent.errors import ChefError
    ws = Workspace.create()
    ws.lock().acquire()
    try:
        with pytest.raises(ChefError) as exc:
            run_chef("x", project_id=ws.id, on_event=lambda e: None)
        assert exc.value.code == "busy"
    finally:
        ws.lock().release()
