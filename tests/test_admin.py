"""Admin analytics accuracy, date filters, search, management safeguards — all against real rows."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import update

from app.db import session_scope
from app.models import AuditEvent, User, UserSession
from tests.conftest import login, make_user, run_ws


def _backdate_user(email: str, days: int) -> None:
    with session_scope() as db:
        db.execute(update(User).where(User.email == email)
                   .values(created_at=datetime.now(timezone.utc) - timedelta(days=days)))


def _seed():
    """admin (today), u1 today, u2 3 days ago, u3 20 days ago, u4 200 days ago (inactive)."""
    make_user("admin@example.com", role="admin", name="Ada Admin")
    make_user("u1@example.com", name="Linus One", api_key="sk-u1KEY11111111111111111111111")
    make_user("u2@example.com", name="Barbara Two")
    make_user("u3@example.com", name="Ken Three")
    make_user("u4@example.com", name="Margaret Four", active=False)
    _backdate_user("u2@example.com", 3)
    _backdate_user("u3@example.com", 20)
    _backdate_user("u4@example.com", 200)
    return login("admin@example.com")


def test_overview_counts_are_exact(fake_llm):
    admin = _seed()
    run_ws(admin, {"prompt": "Build an adder"})
    run_ws(login("u1@example.com"), {"prompt": "Build an adder"})
    o = admin.get("/api/admin/overview").json()
    assert o["total_users"] == 5 and o["active_accounts"] == 4 and o["admins"] == 1
    assert o["new_today"] == 2  # admin + u1
    assert o["new_7d"] == 3 and o["new_30d"] == 4
    assert o["active_users_7d"] == 2  # admin and u1 have sessions
    assert o["total_projects"] == 2 and o["total_runs"] == 2 and o["runs_in_progress"] == 0
    assert o["total_agent_executions"] >= 8
    assert o["input_tokens"] > 0 and o["users_with_api_key"] == 1


def test_registration_series_respects_ranges():
    admin = _seed()
    week = admin.get("/api/admin/analytics/registrations", params={"range": "7d"}).json()
    assert week["granularity"] == "day" and len(week["series"]) == 7
    assert week["total"] == 3 and week["baseline"] == 2  # u3 and u4 are older
    assert week["series"][-1]["value"] == 2 and week["series"][-1]["cumulative"] == 5
    assert week["growth"]["current"] == 3

    month = admin.get("/api/admin/analytics/registrations", params={"range": "30d"}).json()
    assert month["total"] == 4 and len(month["series"]) == 30

    weekly = admin.get("/api/admin/analytics/registrations", params={"range": "90d", "granularity": "week"}).json()
    assert weekly["granularity"] == "week" and sum(p["value"] for p in weekly["series"]) == 4

    year = admin.get("/api/admin/analytics/registrations", params={"range": "12m"}).json()
    assert year["granularity"] == "month" and year["total"] == 5 and year["series"][-1]["cumulative"] == 5

    everything = admin.get("/api/admin/analytics/registrations", params={"range": "all"}).json()
    assert everything["total"] == 5 and everything["growth"] is None

    assert admin.get("/api/admin/analytics/registrations", params={"range": "5y"}).status_code == 422


def test_usage_and_agent_analytics(fake_llm):
    admin = _seed()
    run_ws(admin, {"prompt": "Build an adder"})
    run_ws(login("u1@example.com"), {"prompt": "Build an adder"})
    u = admin.get("/api/admin/analytics/usage", params={"range": "7d"}).json()
    assert sum(p["value"] for p in u["projects"]) == 2
    assert u["run_totals"]["completed"] == 2 and u["run_totals"]["failed"] == 0
    assert u["by_source"]["platform"]["input_tokens"] > 0 and u["by_source"]["user"]["input_tokens"] > 0
    o = admin.get("/api/admin/overview").json()
    assert u["by_source"]["platform"]["input_tokens"] + u["by_source"]["user"]["input_tokens"] == o["input_tokens"]
    assert sum(p["platform"] + p["user"] for p in u["tokens"]) == o["input_tokens"] + o["output_tokens"]
    assert u["pricing_configured"] is False and u["estimated_cost"] is None  # no guessed prices
    assert u["avg_run_duration_s"] is not None

    a = admin.get("/api/admin/analytics/agents", params={"range": "30d"}).json()
    by = {x["agent"]: x for x in a["agents"]}
    assert by["planner"]["executions"] == 2 and by["planner"]["succeeded"] == 2
    assert by["coder"]["executions"] >= 8  # one per file per run, plus repairs
    assert by["validator"]["tokens"] > 0 and a["validation_passed_runs"] == 2


def test_cost_estimate_only_with_configured_pricing(fake_llm, monkeypatch):
    monkeypatch.setenv("CHEF_MODEL_PRICING", '{"gpt-test": [2.0, 8.0]}')
    from app import config
    config.get_app_settings.cache_clear()
    admin = _seed()
    run_ws(admin, {"prompt": "Build an adder"})
    u = admin.get("/api/admin/analytics/usage").json()
    tin, tout = u["by_source"]["platform"]["input_tokens"], u["by_source"]["platform"]["output_tokens"]
    assert u["estimated_cost"] == round((tin * 2 + tout * 8) / 1e6, 4)


def test_user_search_filters_and_detail():
    admin = _seed()
    r = admin.get("/api/admin/users", params={"q": "barb"}).json()
    assert r["total"] == 1 and r["users"][0]["email"] == "u2@example.com"
    assert admin.get("/api/admin/users", params={"q": "U3@EXAMPLE"}).json()["total"] == 1
    assert admin.get("/api/admin/users", params={"status": "inactive"}).json()["users"][0]["email"] == "u4@example.com"
    assert admin.get("/api/admin/users", params={"role": "admin"}).json()["total"] == 1
    assert admin.get("/api/admin/users", params={"key": "set"}).json()["users"][0]["email"] == "u1@example.com"
    page = admin.get("/api/admin/users", params={"page_size": 5, "sort": "oldest"}).json()
    assert page["total"] == 5 and page["users"][0]["email"] == "u4@example.com"
    assert admin.get("/api/admin/users", params={"q": "%"}).json()["total"] == 5  # wildcard stripped, not injected

    uid = page["users"][-1]["id"]
    d = admin.get(f"/api/admin/users/{uid}").json()
    assert "hint" not in d["api_key"] and "password_hash" not in str(d)
    assert admin.get("/api/admin/users/00000000-0000-0000-0000-000000000000").status_code == 404


def test_status_and_role_management_safeguards():
    admin = _seed()
    me = admin.get("/api/auth/me").json()["user"]
    users = {u["email"]: u for u in admin.get("/api/admin/users").json()["users"]}

    assert admin.patch(f"/api/admin/users/{me['id']}/status", json={"is_active": False}).status_code == 403
    assert admin.patch(f"/api/admin/users/{me['id']}/role", json={"role": "user", "confirm_email": me["email"]}).status_code == 403

    u1 = login("u1@example.com")
    r = admin.patch(f"/api/admin/users/{users['u1@example.com']['id']}/status", json={"is_active": False})
    assert r.status_code == 200 and r.json()["user"]["is_active"] is False
    assert u1.get("/api/auth/me").status_code == 401  # sessions revoked immediately
    assert admin.patch(f"/api/admin/users/{users['u1@example.com']['id']}/status", json={"is_active": True}).status_code == 200

    # Promote u2, then the last-admin rule protects demotions properly.
    u2 = users["u2@example.com"]
    admin.patch(f"/api/admin/users/{u2['id']}/role", json={"role": "admin", "confirm_email": "u2@example.com"})
    assert admin.patch(f"/api/admin/users/{u2['id']}/role", json={"role": "user", "confirm_email": "u2@example.com"}).status_code == 200

    with session_scope() as db:
        types = [e.event_type for e in db.query(AuditEvent).all()]
    assert types.count("admin.role_changed") == 2 and "admin.user_deactivated" in types


def test_activity_feed_filters_and_never_contains_secrets(fake_llm):
    admin = _seed()
    from tests.conftest import new_client
    new_client().post("/api/auth/login", json={"email": "u2@example.com", "password": "Wrong-Password-9"})
    login("u1@example.com").put("/api/account/api-key", json={"api_key": "sk-NEWkey99999999999999999999999"})

    sec = admin.get("/api/admin/activity", params={"category": "security"}).json()
    assert {e["type"] for e in sec["events"]} >= {"auth.login_failed", "credential.saved"}
    logins = admin.get("/api/admin/activity", params={"category": "logins"}).json()
    assert all(e["type"] in ("auth.login", "auth.logout") for e in logins["events"])
    warn = admin.get("/api/admin/activity", params={"severity": "warning"}).json()
    assert all(e["severity"] == "warning" for e in warn["events"])
    everything = admin.get("/api/admin/activity", params={"range": "all"}).text
    assert "Wrong-Password-9" not in everything and "sk-NEWkey" not in everything and "9999" not in everything


def test_audit_helper_drops_sensitive_fields():
    from app.audit import audit
    with session_scope() as db:
        audit(db, "test.event", password="hunter2", api_key="sk-x", session_token="t", prompt="secret plan", ok=1)
    with session_scope() as db:
        assert db.query(AuditEvent).one().details == {"ok": 1}


def test_active_user_metrics_use_session_activity():
    admin = _seed()
    login("u1@example.com")
    with session_scope() as db:
        u1 = db.query(User).filter(User.email == "u1@example.com").one()
        db.execute(update(UserSession).where(UserSession.user_id == u1.id)
                   .values(last_seen_at=datetime.now(timezone.utc) - timedelta(days=10)))
    o = admin.get("/api/admin/overview").json()
    assert o["active_users_7d"] == 1 and o["active_users_30d"] == 2
