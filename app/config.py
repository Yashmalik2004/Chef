"""SaaS / platform configuration (database, sessions, encryption, email, limits).

Agent and OpenAI settings live in ``agent.config``; both read the same .env.
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from functools import lru_cache

from agent.config import get_settings as get_agent_settings  # noqa: F401  (ensures .env is loaded)


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int, lo: int, hi: int) -> int:
    try:
        return max(lo, min(hi, int(os.getenv(name, ""))))
    except ValueError:
        return default


def _pricing() -> dict[str, tuple[float, float]]:
    """CHEF_MODEL_PRICING='{"gpt-4.1": [2.0, 8.0]}' → USD per 1M input/output tokens."""
    raw = os.getenv("CHEF_MODEL_PRICING", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        return {str(k): (float(v[0]), float(v[1])) for k, v in data.items()}
    except (ValueError, TypeError, IndexError, KeyError):
        return {}


@dataclass(frozen=True)
class AppSettings:
    env: str
    database_url: str
    encryption_keys: dict[int, bytes]  # version → 32-byte AES key
    active_key_version: int
    public_url: str
    allowed_origins: list[str]
    cookie_secure: bool
    session_idle_minutes: int
    session_max_days: int
    require_email_verification: bool
    smtp_host: str
    smtp_port: int
    smtp_username: str
    smtp_password: str
    smtp_from: str
    smtp_starttls: bool
    max_concurrent_runs: int
    max_runs_per_user: int
    login_max_failures: int
    login_lockout_minutes: int
    single_instance: bool
    serve_frontend: bool
    model_pricing: dict[str, tuple[float, float]] = field(default_factory=dict)
    env_source: str = "explicit"  # how ``env`` was decided, for the startup log

    @property
    def is_production(self) -> bool:
        return self.env == "production"

    @property
    def email_enabled(self) -> bool:
        return bool(self.smtp_host and self.smtp_from)

    @property
    def encryption_configured(self) -> bool:
        return bool(self.encryption_keys)


def _encryption_keys() -> tuple[dict[int, bytes], int]:
    """CHEF_ENCRYPTION_KEY = base64 of 32 random bytes (current key).
    CHEF_ENCRYPTION_KEYS_OLD = 'version:base64,…' for rotation (decrypt-only)."""
    keys: dict[int, bytes] = {}
    version = _int("CHEF_ENCRYPTION_KEY_VERSION", 1, 1, 10_000)
    raw = os.getenv("CHEF_ENCRYPTION_KEY", "").strip()
    if raw:
        try:
            key = base64.b64decode(raw, validate=True)
        except ValueError:
            key = b""
        if len(key) == 32:
            keys[version] = key
    for item in filter(None, os.getenv("CHEF_ENCRYPTION_KEYS_OLD", "").split(",")):
        try:
            v, b64 = item.split(":", 1)
            k = base64.b64decode(b64.strip(), validate=True)
            if len(k) == 32:
                keys.setdefault(int(v), k)
        except ValueError:
            continue
    return keys, version


_NON_PRODUCTION = {"development": "development", "dev": "development", "local": "development", "test": "test"}
# Set by hosting platforms; seeing one means the app is deployed, not on a laptop.
_HOSTING_MARKERS = ("VERCEL", "RENDER", "RAILWAY_ENVIRONMENT", "FLY_APP_NAME", "K_SERVICE", "DYNO",
                    "AWS_LAMBDA_FUNCTION_NAME", "AWS_EXECUTION_ENV", "WEBSITE_SITE_NAME", "KUBERNETES_SERVICE_HOST")
_LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]", "0.0.0.0")


def _resolve_env() -> tuple[str, str]:
    """Return ``(env, how)``. Fails closed: anything not clearly local is treated as production.

    - An explicit ``CHEF_ENV`` of development/dev/local/test is honoured; any other value
      (``production``, ``prod``, a typo, ``staging``) means production.
    - Without ``CHEF_ENV``, a hosting-platform marker or a non-localhost ``CHEF_PUBLIC_URL``
      means production; only a plain local run defaults to development.
    """
    raw = (os.getenv("CHEF_ENV") or "").strip().lower()
    if raw:
        if raw in _NON_PRODUCTION:
            return _NON_PRODUCTION[raw], "explicit"
        return "production", "explicit" if raw == "production" else f"unrecognised CHEF_ENV={raw!r}"
    marker = next((m for m in _HOSTING_MARKERS if os.getenv(m)), None)
    if marker:
        return "production", f"CHEF_ENV unset; hosting platform detected ({marker})"
    public_url = (os.getenv("CHEF_PUBLIC_URL") or "").strip().lower()
    if public_url and not any(f"://{h}" in public_url for h in _LOCAL_HOSTS):
        return "production", "CHEF_ENV unset; CHEF_PUBLIC_URL is not a localhost address"
    return "development", "CHEF_ENV unset; local run"


@lru_cache(maxsize=1)
def get_app_settings() -> AppSettings:
    env, env_source = _resolve_env()
    public_url = (os.getenv("CHEF_PUBLIC_URL") or "http://localhost:5173").rstrip("/")
    origins = {public_url}
    if env != "production":
        origins |= {"http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"}
    extra = os.getenv("CHEF_ALLOWED_ORIGINS", "") + "," + os.getenv("FRONTEND_URL", "")  # FRONTEND_URL: legacy name
    origins |= {o.strip().rstrip("/") for o in extra.split(",") if o.strip()}
    keys, version = _encryption_keys()
    return AppSettings(
        env=env,
        database_url=os.getenv("DATABASE_URL") or "postgresql+psycopg://chef:chef_dev_password@127.0.0.1:5432/chef",
        encryption_keys=keys,
        active_key_version=version,
        public_url=public_url,
        allowed_origins=sorted(origins),
        cookie_secure=_bool("CHEF_COOKIE_SECURE", env == "production"),
        session_idle_minutes=_int("CHEF_SESSION_IDLE_MINUTES", 60 * 24, 5, 60 * 24 * 30),
        session_max_days=_int("CHEF_SESSION_MAX_DAYS", 14, 1, 90),
        require_email_verification=_bool("CHEF_REQUIRE_EMAIL_VERIFICATION", False),
        smtp_host=os.getenv("SMTP_HOST", "").strip(),
        smtp_port=_int("SMTP_PORT", 587, 1, 65535),
        smtp_username=os.getenv("SMTP_USERNAME", ""),
        smtp_password=os.getenv("SMTP_PASSWORD", ""),
        smtp_from=os.getenv("SMTP_FROM", "").strip(),
        smtp_starttls=_bool("SMTP_STARTTLS", True),
        max_concurrent_runs=_int("CHEF_MAX_CONCURRENT_RUNS", 8, 1, 256),
        max_runs_per_user=_int("CHEF_MAX_RUNS_PER_USER", 1, 1, 10),
        login_max_failures=_int("CHEF_LOGIN_MAX_FAILURES", 5, 3, 50),
        login_lockout_minutes=_int("CHEF_LOGIN_LOCKOUT_MINUTES", 15, 1, 24 * 60),
        single_instance=_bool("CHEF_SINGLE_INSTANCE", True),
        serve_frontend=_bool("CHEF_SERVE_FRONTEND", env == "production"),
        model_pricing=_pricing(),
        env_source=env_source,
    )
