"""Authorisation, API-key handling and multi-user isolation."""

import threading
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.db import session_scope
from app.models import Project, Run, UserApiCredential
from tests.conftest import PLATFORM_KEY, login, make_user, new_client, run_ws

USER_KEY = "sk-userOWNkey11111111111111111111"


# ── role-based access ────────────────────────────────────────────────────────
def test_unauthenticated_requests_are_rejected():
    c = new_client()
    for method, path in [("get", "/api/projects"), ("get", "/api/account/api-key"), ("get", "/api/admin/overview"),
                         ("get", "/api/admin/users"), ("post", "/api/voice/speak")]:
        r = getattr(c, method)(path)
        assert r.status_code in (401, 403, 422), (path, r.status_code)
        if r.status_code != 422:
            assert r.json()["error"]["code"] == "unauthenticated"
    events = run_ws(c, {"prompt": "Build x"})
    assert events[0]["code"] == "unauthenticated"


def test_normal_user_cannot_reach_admin_api(user_client):
    for path in ["/api/admin/overview", "/api/admin/users", "/api/admin/analytics/registrations",
                 "/api/admin/analytics/usage", "/api/admin/analytics/agents", "/api/admin/activity", "/api/admin/settings"]:
        r = user_client.get(path)
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", path
    assert user_client.patch("/api/admin/settings", json={"registration_open": False}).status_code == 403


def test_user_cannot_escalate_own_role(user_client):
    me = user_client.get("/api/auth/me").json()["user"]
    r = user_client.patch(f"/api/admin/users/{me['id']}/role", json={"role": "admin", "confirm_email": me["email"]})
    assert r.status_code == 403
    r = user_client.patch("/api/account/profile", json={"full_name": "New Name", "role": "admin"})
    assert r.status_code == 200 and r.json()["user"]["role"] == "user"


def test_role_is_read_from_database_each_request(user_client):
    """Promoting a user in the DB takes effect; their old session is revoked by the admin API."""
    make_user("admin@example.com", role="admin")
    admin = login("admin@example.com")
    me = user_client.get("/api/auth/me").json()["user"]
    r = admin.patch(f"/api/admin/users/{me['id']}/role", json={"role": "admin", "confirm_email": "wrong@example.com"})
    assert r.status_code == 400  # confirmation required
    r = admin.patch(f"/api/admin/users/{me['id']}/role", json={"role": "admin", "confirm_email": me["email"]})
    assert r.status_code == 200 and r.json()["user"]["role"] == "admin"
    assert user_client.get("/api/auth/me").status_code == 401  # forced re-login
    assert login("user@example.com").get("/api/admin/overview").status_code == 200


# ── API keys ─────────────────────────────────────────────────────────────────
def test_api_key_lifecycle_encrypted_and_never_returned():
    make_user("ann@example.com")
    c = login("ann@example.com")
    assert c.get("/api/account/api-key").json()["configured"] is False

    r = c.put("/api/account/api-key", json={"api_key": "not-a-key-at-all"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_key_format"
    r = c.put("/api/account/api-key", json={"api_key": "sk-BADkey000000000000000000000"})
    assert r.json()["error"]["code"] == "api_key_rejected" and "sk-BAD" not in r.text

    r = c.put("/api/account/api-key", json={"api_key": USER_KEY})
    assert r.status_code == 200
    view = r.json()
    assert view == {**view, "configured": True, "status": "valid", "hint": "…1111"}
    assert USER_KEY not in r.text and USER_KEY[3:-4] not in c.get("/api/auth/me").text

    with session_scope() as db:
        row = db.scalar(select(UserApiCredential))
        assert USER_KEY.encode() not in row.encrypted_api_key and row.key_version == 1
        # Raw scan of the whole table: the key is not stored anywhere in plain text.
        dump = db.execute(text("SELECT encrypted_api_key::text || key_hint FROM user_api_credentials")).scalar()
        assert USER_KEY not in dump

    assert c.post("/api/account/api-key/validate").json()["status"] == "valid"
    assert c.delete("/api/account/api-key").json()["configured"] is False
    with session_scope() as db:
        assert db.scalar(select(UserApiCredential)) is None


def test_ciphertext_is_bound_to_its_owner():
    from agent.errors import ChefError
    from app.security import decrypt_secret, encrypt_secret

    a, b = uuid.uuid4(), uuid.uuid4()
    blob, _ = encrypt_secret(USER_KEY, a)
    assert decrypt_secret(blob, a) == USER_KEY
    with pytest.raises(ChefError):
        decrypt_secret(blob, b)  # copied to another user's row → fails authentication
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(ChefError):
        decrypt_secret(tampered, a)


def test_credential_resolution_by_role():
    from app.credentials import resolve_credential
    from app.models import User
    from agent.errors import ChefError

    admin_id = make_user("admin@example.com", role="admin")
    user_id = make_user("user@example.com", api_key=USER_KEY)
    nokey_id = make_user("nokey@example.com")
    with session_scope() as db:
        admin_cred = resolve_credential(db, db.get(User, admin_id))
        assert admin_cred.source == "platform" and admin_cred.api_key.get_secret_value() == PLATFORM_KEY
        user_cred = resolve_credential(db, db.get(User, user_id))
        assert user_cred.source == "user" and user_cred.api_key.get_secret_value() == USER_KEY
        with pytest.raises(ChefError) as exc:
            resolve_credential(db, db.get(User, nokey_id))
        assert exc.value.code == "api_key_required"
        assert PLATFORM_KEY not in repr(admin_cred) and USER_KEY not in str(user_cred)


def test_user_without_key_is_blocked_and_cannot_use_platform_key(fake_llm):
    make_user("nokey@example.com")
    c = login("nokey@example.com")
    events = run_ws(c, {"prompt": "Build an adder", "credential_source": "platform", "use_platform_key": True})
    assert events[0]["type"] == "error" and events[0]["code"] == "api_key_required"
    assert fake_llm.calls == []  # no model call was made with any key
    assert c.post("/api/voice/speak", json={"text": "hi"}).json()["error"]["code"] == "api_key_required"


def test_admin_needs_no_personal_key_and_cannot_save_one(admin_client):
    view = admin_client.get("/api/account/api-key").json()
    assert view["mode"] == "platform" and view["configured"] is True
    r = admin_client.put("/api/account/api-key", json={"api_key": USER_KEY})
    assert r.status_code == 400 and r.json()["error"]["code"] == "not_applicable"


def test_platform_key_never_reaches_any_response(admin_client, user_client, fake_llm):
    events = run_ws(admin_client, {"prompt": "Build an adder"})
    pid = events[-1]["project"]["id"]
    bodies = [str(events), admin_client.get("/api/auth/me").text, admin_client.get("/api/config").text,
              admin_client.get("/api/admin/settings").text, admin_client.get(f"/api/projects/{pid}").text,
              admin_client.get("/api/admin/users").text, user_client.get("/api/auth/me").text]
    for body in bodies:
        assert PLATFORM_KEY not in body and "platformTESTkey" not in body


def test_rejected_user_key_is_marked_invalid(fake_llm, monkeypatch, user_client):
    from agent.errors import ChefError

    def reject(*a, **k):
        raise ChefError("auth_failed", "OpenAI rejected the API key.")

    monkeypatch.setattr("agent.llm.structured_call", reject)
    events = run_ws(user_client, {"prompt": "Build an adder"})
    assert events[-1]["run"]["error"]["code"] == "auth_failed"
    assert user_client.get("/api/account/api-key").json()["status"] == "invalid"
    events = run_ws(user_client, {"prompt": "Build an adder"})
    assert events[0]["code"] == "api_key_invalid"


# ── isolation ────────────────────────────────────────────────────────────────
def test_users_cannot_see_or_touch_each_others_projects(fake_llm):
    make_user("alice@example.com", api_key=USER_KEY)
    make_user("bob@example.com", api_key="sk-bobKEY2222222222222222222222")
    alice, bob = login("alice@example.com"), login("bob@example.com")

    events = run_ws(alice, {"prompt": "Build an adder"})
    pid = events[-1]["project"]["id"]
    assert events[-1]["run"]["credential_source"] == "user"

    assert bob.get("/api/projects").json()["projects"] == []
    for path in [f"/api/projects/{pid}", f"/api/projects/{pid}/file?path=app.js", f"/api/projects/{pid}/download"]:
        r = bob.get(path)
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found", path  # same as nonexistent
    assert bob.delete(f"/api/projects/{pid}").status_code == 404
    # Follow-up on someone else's project id is refused before any model call.
    calls = len(fake_llm.calls)
    events = run_ws(bob, {"prompt": "Steal it", "project_id": pid})
    assert events[0]["code"] == "not_found" and len(fake_llm.calls) == calls
    assert alice.get(f"/api/projects/{pid}").status_code == 200


def test_workspaces_are_stored_per_user(fake_llm, tmp_path):
    a = make_user("alice@example.com", api_key=USER_KEY)
    alice = login("alice@example.com")
    pid = run_ws(alice, {"prompt": "Build an adder"})[-1]["project"]["id"]
    root = tmp_path / "workspaces" / a.hex / uuid.UUID(pid).hex / "files"
    assert (root / "app.js").is_file()
    r = alice.get(f"/api/projects/{pid}/file", params={"path": "../../../../etc/passwd"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_path"


def test_schema_rejects_cross_user_rows():
    """The composite foreign keys make it impossible to attach a run to another user's project."""
    a = make_user("alice@example.com")
    b = make_user("bob@example.com")
    from app.models import Conversation

    with session_scope() as db:
        p = Project(user_id=a, storage_path=f"{a.hex}/{uuid.uuid4().hex}")
        db.add(p)
        db.flush()
        conv = Conversation(user_id=a, project_id=p.id)
        db.add(conv)
        db.flush()
        pid, cid = p.id, conv.id
    with pytest.raises(IntegrityError):
        with session_scope() as db:
            db.add(Run(user_id=b, project_id=pid, conversation_id=cid, prompt="x", mode="create",
                       credential_source="user", model="m"))


def test_concurrent_runs_for_different_users(fake_llm):
    """Two users run at the same time; each gets only their own project, credential and events."""
    make_user("alice@example.com", api_key=USER_KEY)
    make_user("bob@example.com", api_key="sk-bobKEY2222222222222222222222")
    alice, bob = login("alice@example.com"), login("bob@example.com")
    results = {}

    def go(name, client):
        results[name] = run_ws(client, {"prompt": f"Build an adder for {name}"})

    threads = [threading.Thread(target=go, args=(n, c)) for n, c in (("alice", alice), ("bob", bob))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(60)
    a_proj, b_proj = results["alice"][-1]["project"], results["bob"][-1]["project"]
    assert a_proj["id"] != b_proj["id"]
    assert a_proj["runs"][0]["prompt"].endswith("alice") and b_proj["runs"][0]["prompt"].endswith("bob")
    assert [p["id"] for p in alice.get("/api/projects").json()["projects"]] == [a_proj["id"]]
    assert [p["id"] for p in bob.get("/api/projects").json()["projects"]] == [b_proj["id"]]


def test_same_project_cannot_run_twice_concurrently(fake_llm, user_client):
    pid = run_ws(user_client, {"prompt": "Build an adder"})[-1]["project"]["id"]
    with session_scope() as db:
        db.execute(text("UPDATE projects SET status='running', updated_at=now()"))
    events = run_ws(user_client, {"prompt": "Change it", "project_id": pid})
    assert events[0]["code"] == "busy"
    assert user_client.delete(f"/api/projects/{pid}").json()["error"]["code"] == "busy"


def test_per_user_concurrency_limit(fake_llm, user_client):
    run_ws(user_client, {"prompt": "Build an adder"})
    with session_scope() as db:
        db.execute(text("UPDATE runs SET status='running'"))
    events = run_ws(user_client, {"prompt": "Another project"})
    assert events[0]["code"] == "busy"


def test_global_capacity_limit(fake_llm, user_client, monkeypatch):
    monkeypatch.setenv("CHEF_MAX_CONCURRENT_RUNS", "1")
    from app import config
    config.get_app_settings.cache_clear()
    from app.runs import slots
    slots.active = 1
    events = run_ws(user_client, {"prompt": "Build an adder"})
    assert events[0]["code"] == "server_busy"
    slots.active = 0


def test_reveal_is_not_available_to_normal_users(fake_llm, user_client):
    pid = run_ws(user_client, {"prompt": "Build an adder"})[-1]["project"]["id"]
    assert user_client.post(f"/api/projects/{pid}/reveal").status_code == 403


# ── production defaults fail closed ──────────────────────────────────────────

import pytest as _pytest

from app.config import _HOSTING_MARKERS, _resolve_env


def _clear_env(monkeypatch):
    for name in ("CHEF_ENV", "CHEF_PUBLIC_URL", *_HOSTING_MARKERS):
        monkeypatch.delenv(name, raising=False)


@_pytest.mark.parametrize("value,expected", [
    ("development", "development"), ("dev", "development"), ("local", "development"), ("test", "test"),
    ("production", "production"), ("prod", "production"), ("staging", "production"), ("prodution", "production"),
])
def test_explicit_chef_env(monkeypatch, value, expected):
    _clear_env(monkeypatch)
    monkeypatch.setenv("CHEF_ENV", value)
    assert _resolve_env()[0] == expected


def test_unset_chef_env_is_development_only_for_local_runs(monkeypatch):
    _clear_env(monkeypatch)
    assert _resolve_env()[0] == "development"
    monkeypatch.setenv("CHEF_PUBLIC_URL", "http://localhost:5173")
    assert _resolve_env()[0] == "development"


@_pytest.mark.parametrize("marker", ["VERCEL", "RENDER", "K_SERVICE", "AWS_LAMBDA_FUNCTION_NAME"])
def test_unset_chef_env_on_hosting_platform_is_production(monkeypatch, marker):
    _clear_env(monkeypatch)
    monkeypatch.setenv(marker, "1")
    env, how = _resolve_env()
    assert env == "production" and marker in how


def test_unset_chef_env_with_public_url_is_production(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("CHEF_PUBLIC_URL", "https://chef.example.com")
    assert _resolve_env()[0] == "production"


def test_inferred_production_locks_down_settings(monkeypatch):
    from app.config import get_app_settings
    _clear_env(monkeypatch)
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.setenv("CHEF_PUBLIC_URL", "https://chef.example.com")
    monkeypatch.delenv("CHEF_COOKIE_SECURE", raising=False)
    get_app_settings.cache_clear()
    try:
        s = get_app_settings()
        assert s.is_production and s.cookie_secure
        assert not any("localhost" in o or "127.0.0.1" in o for o in s.allowed_origins)
    finally:
        get_app_settings.cache_clear()


def test_auth_error_message_does_not_name_server_settings():
    import httpx
    import openai
    from agent.errors import to_chef_error
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    exc = openai.AuthenticationError("Incorrect API key provided: sk-proj-AbCdEf1234567890GhIjKlMnOp.",
                                     response=httpx.Response(401, request=req), body=None)
    msg = to_chef_error(exc).message
    assert ".env" not in msg and "OPENAI_API" not in msg and "sk-" not in msg
