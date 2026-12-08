"""Rate limits for authentication, account, voice and run endpoints, stored in PostgreSQL.

Each counted request is a row in ``rate_limit_hits``; a request is refused when
its bucket already has ``limit`` rows inside the sliding window. Because the
state lives in the database, limits hold across server processes, restarts and
serverless instances (where an in-memory limiter would reset on every cold
start).

- Hits are written in their own transaction, so a request that later fails
  (wrong password, invalid body) still counts.
- A per-key transaction-level advisory lock makes check-and-insert atomic, so
  parallel requests cannot slip past the limit together.
- Keys (IP addresses, user ids) are stored only as SHA-256 hashes, and rows are
  deleted once they are older than the longest window.

Per-account lockout (users.failed_login_count / locked_until) is separate and
unchanged. An edge rate limit (reverse proxy / CDN) is still recommended in
front of the app; see DEPLOYMENT.md.
"""

from __future__ import annotations

import hashlib
import random
from datetime import timedelta

from sqlalchemy import delete, func, insert, select, text

from agent.errors import ChefError
from app.db import get_engine
from app.models import RateLimitHit

LIMITS: dict[str, tuple[int, int]] = {
    "login": (10, 300),          # per IP: 10 attempts / 5 min
    "register": (5, 3600),       # per IP: 5 accounts / hour
    "verify": (10, 3600),
    "password": (10, 900),
    "api_key": (10, 600),        # key saves/validations per user
    "voice": (60, 3600),         # transcriptions/speech per user
    "run": (30, 3600),           # runs per user per hour
}
RETENTION = timedelta(seconds=max(w for _, w in LIMITS.values()))
_CLEANUP_PROBABILITY = 0.02  # prune old rows on ~1 in 50 requests


def _key_hash(bucket: str, key: str) -> str:
    return hashlib.sha256(f"{bucket}:{key}".encode()).hexdigest()


def enforce(bucket: str, key: str) -> None:
    """Count one request; raise ``ChefError('rate_limited')`` if the bucket's limit is reached."""
    limit, window_s = LIMITS[bucket]
    kh = _key_hash(bucket, key)
    with get_engine().begin() as conn:
        # Serialise concurrent requests for the same bucket+key until this transaction ends.
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": kh})
        since = func.now() - timedelta(seconds=window_s)
        count, retry_s = conn.execute(
            select(
                func.count(),
                func.extract("epoch", func.min(RateLimitHit.created_at) + timedelta(seconds=window_s) - func.now()),
            ).where(RateLimitHit.bucket == bucket, RateLimitHit.key_hash == kh, RateLimitHit.created_at > since)
        ).one()
        if count >= limit:
            retry = max(1, int(retry_s or 0) + 1)
            raise ChefError("rate_limited", f"Too many attempts. Try again in {retry} seconds.", retryable=True)
        conn.execute(insert(RateLimitHit).values(bucket=bucket, key_hash=kh))
        if random.random() < _CLEANUP_PROBABILITY:
            conn.execute(delete(RateLimitHit).where(RateLimitHit.created_at < func.now() - RETENTION))


def prune_expired() -> int:
    """Delete hits older than the longest window. Returns the number removed."""
    with get_engine().begin() as conn:
        return conn.execute(delete(RateLimitHit).where(RateLimitHit.created_at < func.now() - RETENTION)).rowcount
