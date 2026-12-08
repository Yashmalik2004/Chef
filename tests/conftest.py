"""Test fixtures.

IMPORTANT: these tests replace OpenAI with scripted fakes. They verify the
orchestration, persistence, authentication, authorisation, isolation and
analytics against a real PostgreSQL database (``chef_test``) — NOT model
quality or real API connectivity. Real API verification is done separately
with ``scripts/verify_openai.py``.

Requires the test database: ``docker compose up -d db`` (creates chef_test).
Override with CHEF_TEST_DATABASE_URL.
"""

from __future__ import annotations

import base64
import os
import sys
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TEST_DB = os.getenv("CHEF_TEST_DATABASE_URL", "postgresql+psycopg://chef:chef_dev_password@127.0.0.1:5432/chef_test")
if not TEST_DB.rstrip("/").endswith("_test"):
    raise RuntimeError("Refusing to run tests against a database whose name doesn't end in _test.")

# Deterministic, obviously-fake secrets. Set before any app module reads the environment.
PLATFORM_KEY = "sk-platformTESTkey0000000000000000"
os.environ.update({
    "DATABASE_URL": TEST_DB,
    "CHEF_ENV": "test",
    "CHEF_ENCRYPTION_KEY": base64.b64encode(b"k" * 32).decode(),
    "OPENAI_API": PLATFORM_KEY,
    "OPENAI_MODEL": "gpt-test",
    "CHEF_MAX_REPAIR_ROUNDS": "2",
})
for var in ("SMTP_HOST", "SMTP_FROM", "CHEF_MODEL_PRICING", "CHEF_REQUIRE_EMAIL_VERIFICATION", "OPENAI_API_KEY"):
    os.environ.pop(var, None)

PASSWORD = "Correct-Horse-42!"


def _clear_caches():
    from agent import config
    from app import config as app_config

    config.get_settings.cache_clear()
    app_config.get_app_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def database():
    """Build the schema from the migrations (downgrade to base, then upgrade) once per session."""
    from alembic import command
    from alembic.config import Config

    _clear_caches()
    from app.db import reset_engine

    reset_engine()
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    command.downgrade(cfg, "base")
    command.upgrade(cfg, "head")
    yield
    reset_engine()


@pytest.fixture(autouse=True)
def clean_state(tmp_path, monkeypatch, database):
    monkeypatch.setenv("CHEF_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    _clear_caches()
    from sqlalchemy import text

    from app.db import get_engine
    from app.models import Base
    from app.runs import slots

    tables = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    slots.active = 0
    # No test may reach OpenAI: key validation is replaced by a deterministic fake.
    monkeypatch.setattr("app.credentials._check_key_with_openai",
                        lambda key: "invalid" if "BAD" in key else ("unverified" if "FLAKY" in key else "valid"))
    yield
    _clear_caches()


@pytest.fixture
def fake_llm(monkeypatch):
    from tests.fakes import ScriptedLLM

    fake = ScriptedLLM()
    monkeypatch.setattr("agent.llm.structured_call", fake)
    return fake


# ── helpers ──────────────────────────────────────────────────────────────────
def make_user(email: str, *, role: str = "user", password: str = PASSWORD, api_key: str | None = None,
              name: str = "Test User", active: bool = True, must_change_password: bool = False) -> uuid.UUID:
    from app.db import session_scope
    from app.models import User, UserApiCredential
    from app.security import encrypt_secret, hash_password, key_hint

    with session_scope() as db:
        user = User(full_name=name, email=email.lower(), password_hash=hash_password(password), role=role,
                    is_active=active, must_change_password=must_change_password)
        db.add(user)
        db.flush()
        if api_key:
            blob, version = encrypt_secret(api_key, user.id)
            db.add(UserApiCredential(user_id=user.id, encrypted_api_key=blob, key_version=version,
                                     key_hint=key_hint(api_key), key_status="valid"))
        return user.id


def new_client():
    from fastapi.testclient import TestClient

    import server

    return TestClient(server.app)


def login(email: str, password: str = PASSWORD):
    """A TestClient signed in as ``email`` with its CSRF header set."""
    client = new_client()
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    client.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return client


def run_ws(client, payload: dict) -> list[dict]:
    from starlette.websockets import WebSocketDisconnect

    events = []
    with client.websocket_connect("/ws") as ws:
        ws.send_json(payload)
        while True:
            try:
                ev = ws.receive_json()
            except WebSocketDisconnect:
                break
            events.append(ev)
            if ev["type"] in ("run_completed",) or (ev["type"] == "error" and not any(e["type"] == "run_started" for e in events)):
                break
    return events


@pytest.fixture
def user_client():
    make_user("user@example.com", api_key="sk-userOWNkey11111111111111111111")
    return login("user@example.com")


@pytest.fixture
def admin_client():
    make_user("admin@example.com", role="admin", name="Ada Admin")
    return login("admin@example.com")
