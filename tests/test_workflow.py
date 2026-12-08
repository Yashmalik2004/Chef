"""End-to-end LangGraph workflow tests with the scripted fake LLM (runner level, plus DB persistence)."""

import threading
import uuid

from pydantic import SecretStr

from agent.llm import Credential
from agent.runner import run_chef
from agent.workspace import Workspace
from tests.conftest import make_user
from tests.fakes import GOOD_JS, make_plan

CRED = Credential(api_key=SecretStr("sk-fake-for-tests-000000000000"), source="platform")


def new_ws() -> Workspace:
    return Workspace.for_project(uuid.uuid4(), uuid.uuid4())


def collect():
    events = []
    return events, events.append


def test_create_run_with_validation_and_repair(fake_llm):
    events, sink = collect()
    ws = new_ws()
    out = run_chef("Build an adder web page", workspace=ws, credential=CRED, on_event=sink)

    assert out.status == "completed"
    assert out.validation_passed is True
    assert out.repair_rounds == 1  # broken math.js was caught by static checks and repaired

    started = [e["agent"] for e in events if e["type"] == "agent_started"]
    assert started[:2] == ["planner", "architect"] and "validator" in started
    repair = next(e for e in events if e["type"] == "repair_scheduled")
    assert [t["filepath"] for t in repair["tasks"]] == ["math.js"]
    reports = [e for e in events if e["type"] == "validation_report"]
    assert reports[0]["passed"] is False and reports[0]["stage"] == "static"
    assert reports[-1]["passed"] is True and reports[-1]["stage"] == "review"
    handoffs = [(e["source"], e["target"]) for e in events if e["type"] == "handoff"]
    assert ("planner", "architect") in handoffs and ("validator", "coder") in handoffs
    assert {e["node"] for e in events if e["type"] == "node_completed"} >= {"planner", "architect", "coder", "validator", "finalize"}
    assert fake_llm.agents_called().count("validator") == 1  # static failure round skipped the LLM review

    assert ws.read_text("math.js") == GOOD_JS
    assert set(ws.list_files()) == {"math.js", "app.js", "style.css", "index.html"}
    assert out.plan.name == "Adder" and out.integration_contract
    assert set(out.files_changed) == {"math.js", "app.js", "style.css", "index.html"}


def test_coder_receives_dependency_context(fake_llm):
    run_chef("Build an adder web page", workspace=new_ws(), credential=CRED, on_event=lambda e: None)
    app_call = next(m for a, m in fake_llm.calls if a == "coder" and "→ app.js" in m[-1][1])
    human = app_call[-1][1]
    assert "DEPENDENCY math.js" in human
    assert "INTEGRATION CONTRACT" in human
    assert "math.js: math.js interface" in human


def test_unrepairable_issues_stop_after_max_rounds(fake_llm):
    fake_llm.code["math.js"] = ["export function add( {\n"]  # always broken
    out = run_chef("Build an adder web page", workspace=new_ws(), credential=CRED, on_event=lambda e: None,
                   max_repair_rounds=1)
    assert out.status == "completed_with_issues"
    assert out.repair_rounds == 1 and out.validation_passed is False


def test_cancellation(fake_llm):
    cancel = threading.Event()

    def sink(e):
        if e["type"] == "plan_ready":
            cancel.set()

    out = run_chef("Build an adder web page", workspace=new_ws(), credential=CRED, on_event=sink, cancel_event=cancel)
    assert out.status == "cancelled" and out.error.code == "cancelled"


def test_run_is_bound_to_its_credential(fake_llm, monkeypatch):
    """Each run builds its own model from the credential it was given."""
    seen = []
    import agent.runner as runner

    real = runner.build_chat_model
    monkeypatch.setattr(runner, "build_chat_model", lambda c: seen.append(c) or real(c))
    user_cred = Credential(api_key=SecretStr("sk-user-cred-000000000000000"), source="user")
    run_chef("Build an adder", workspace=new_ws(), credential=user_cred, on_event=lambda e: None)
    assert seen == [user_cred]
    assert "sk-user" not in repr(user_cred)


# ── through the service layer (persists to PostgreSQL) ───────────────────────
def _service_run(email, prompt, project_id=None):
    from sqlalchemy import select

    from app.db import session_scope
    from app.models import User
    from app.runs import execute_run, prepare_run

    events = []
    with session_scope() as db:
        user = db.scalar(select(User).where(User.email == email))
        prep = prepare_run(db, user, prompt, project_id)
    record = execute_run(prep, events.append)
    return record, events


def test_follow_up_modifies_only_changed_files_and_persists(fake_llm):
    make_user("dev@example.com", role="admin")
    record, events = _service_run("dev@example.com", "Build an adder web page")
    assert events[0]["type"] == "run_started" and events[-1]["type"] == "run_completed"
    project_id = events[0]["project_id"]
    assert record["tokens"]["planner"] == 15 and record["credential_source"] == "platform"

    fake_llm.plan = make_plan(["math.js", "app.js", "style.css", "index.html", "README.md"], changed=["README.md"])
    record2, events2 = _service_run("dev@example.com", "Add a README", project_id)
    assert events2[0]["mode"] == "modify"
    assert record2["files_changed"] == ["README.md"]
    planner_prompt = [m for a, m in fake_llm.calls if a == "planner"][-1][-1][1]
    assert "EXISTING PROJECT PLAN" in planner_prompt and "Build an adder web page" in planner_prompt

    project = events2[-1]["project"]
    assert len(project["runs"]) == 2 and "README.md" in {f["path"] for f in project["files"]}
    assert project["name"] == "Adder" and project["path"] == ""  # server path never exposed

    from sqlalchemy import func, select

    from app.db import session_scope
    from app.models import AgentExecution, Project, UsageRecord
    with session_scope() as db:
        assert db.scalar(select(Project.status)) == "idle"  # lock released
        agents = {a for (a,) in db.execute(select(AgentExecution.agent_name).distinct())}
        assert agents == {"planner", "architect", "coder", "validator"}
        assert db.scalar(select(func.count()).select_from(AgentExecution).where(
            AgentExecution.execution_status != "succeeded")) == 0
        assert db.scalar(select(func.sum(UsageRecord.input_tokens))) > 0


def test_failed_run_is_recorded_and_unlocks(fake_llm, monkeypatch):
    from agent.errors import ChefError

    def boom(*a, **k):
        raise ChefError("quota_exceeded", "Quota exceeded.")

    monkeypatch.setattr("agent.llm.structured_call", boom)
    make_user("dev@example.com", role="admin")
    record, events = _service_run("dev@example.com", "Build something")
    assert record["status"] == "failed" and record["error"]["code"] == "quota_exceeded"
    assert any(e["type"] == "error" and e["code"] == "quota_exceeded" for e in events)

    from sqlalchemy import select

    from app.db import session_scope
    from app.models import AgentExecution, Project
    with session_scope() as db:
        assert db.scalar(select(Project.status)) == "idle"
        assert db.scalar(select(AgentExecution.execution_status)) == "failed"


def test_missing_platform_key_is_reported_safely(monkeypatch):
    monkeypatch.setenv("OPENAI_API", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    from agent import config
    config.get_settings.cache_clear()
    make_user("dev@example.com", role="admin")
    import pytest

    from agent.errors import ChefError
    with pytest.raises(ChefError) as exc:
        _service_run("dev@example.com", "Build something")
    assert exc.value.code == "missing_api_key" and "sk-" not in exc.value.message
