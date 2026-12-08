"""Rate limits are stored in PostgreSQL, so they hold across processes, restarts and serverless instances."""

from __future__ import annotations

import threading

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from agent.errors import ChefError
from app.db import get_engine, session_scope
from app.models import RateLimitHit
from app.ratelimit import LIMITS, enforce, prune_expired
from tests.conftest import make_user, new_client


def _hits(bucket: str) -> int:
    with session_scope() as db:
        return db.scalar(select(func.count()).select_from(RateLimitHit).where(RateLimitHit.bucket == bucket))


def test_limit_survives_a_new_server_instance():
    """A fresh app process has no memory of earlier requests; the limit must still apply."""
    import server
    make_user("ann@example.com")
    first = new_client()
    for i in range(10):
        assert first.post("/api/auth/login", json={"email": f"x{i}@example.com", "password": "Wrong-Password-1"}).status_code == 401
    # A brand-new client against a re-created app (same IP) is still limited.
    with TestClient(server.app) as fresh:
        r = fresh.post("/api/auth/login", json={"email": "ann@example.com", "password": "Wrong-Password-1"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert "seconds" in r.json()["error"]["message"]


def test_failed_requests_still_count():
    # Wrong passwords raise inside the request transaction; the hit is committed separately.
    make_user("ann@example.com")
    c = new_client()
    c.post("/api/auth/login", json={"email": "ann@example.com", "password": "Wrong-Password-1"})
    assert _hits("login") == 1


def test_raw_ip_and_user_ids_are_not_stored():
    enforce("login", "203.0.113.77")
    enforce("voice", "user:1234abcd")
    with get_engine().connect() as conn:
        dump = " ".join(str(v) for row in conn.execute(text("SELECT * FROM rate_limit_hits")) for v in row)
    assert "203.0.113.77" not in dump and "1234abcd" not in dump


def test_limits_are_per_key_and_per_bucket():
    limit, _ = LIMITS["register"]
    for _ in range(limit):
        enforce("register", "198.51.100.1")
    with pytest.raises(ChefError) as e:
        enforce("register", "198.51.100.1")
    assert e.value.code == "rate_limited"
    enforce("register", "198.51.100.2")   # a different IP is unaffected
    enforce("login", "198.51.100.1")      # so is a different bucket


def test_parallel_requests_cannot_exceed_the_limit():
    limit, _ = LIMITS["login"]
    allowed, refused = [], []
    barrier = threading.Barrier(25)

    def attempt():
        barrier.wait()
        try:
            enforce("login", "192.0.2.10")
            allowed.append(1)
        except ChefError:
            refused.append(1)

    threads = [threading.Thread(target=attempt) for _ in range(25)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(allowed) == limit and len(refused) == 25 - limit
    assert _hits("login") == limit


def test_window_expires_and_old_rows_are_pruned():
    limit, window = LIMITS["login"]
    for _ in range(limit):
        enforce("login", "192.0.2.20")
    with pytest.raises(ChefError):
        enforce("login", "192.0.2.20")
    with get_engine().begin() as conn:  # age the hits past the window
        conn.execute(text("UPDATE rate_limit_hits SET created_at = now() - make_interval(secs => :s)"), {"s": window + 1})
    enforce("login", "192.0.2.20")      # allowed again
    with get_engine().begin() as conn:  # age everything past the retention period
        conn.execute(text("UPDATE rate_limit_hits SET created_at = now() - interval '2 hours'"))
    assert prune_expired() == limit + 1
    assert _hits("login") == 0
