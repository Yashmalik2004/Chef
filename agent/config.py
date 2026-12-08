"""Centralised runtime configuration for Chef.

Every tunable value is read from the environment (``.env`` is loaded once,
here). Nothing else in the codebase should call ``os.getenv`` directly.
The OpenAI key is held as a ``SecretStr`` so it never ends up in reprs or logs.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv
from pydantic import SecretStr

PROJECT_DIR = Path(__file__).resolve().parent.parent

# Load the project's .env (read-only; never written to).
load_dotenv(PROJECT_DIR / ".env", override=False)

DEFAULT_MODEL = "gpt-4.1"
DEFAULT_STT_MODEL = "gpt-4o-mini-transcribe"
DEFAULT_TTS_MODEL = "gpt-4o-mini-tts"
DEFAULT_TTS_VOICE = "alloy"


def _int(name: str, default: int, lo: int, hi: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _optional_float(name: str) -> float | None:
    raw = os.getenv(name)
    if not raw or not raw.strip():
        return None
    try:
        return float(raw)
    except ValueError:
        return None


@dataclass(frozen=True)
class Settings:
    openai_api_key: SecretStr | None
    model: str
    temperature: float | None
    stt_model: str
    tts_model: str
    tts_voice: str
    request_timeout: float
    max_retries: int
    structured_output_attempts: int
    max_repair_rounds: int
    max_files: int
    workspaces_dir: Path
    allowed_origins: list[str] = field(default_factory=list)

    @property
    def openai_configured(self) -> bool:
        return bool(self.openai_api_key and self.openai_api_key.get_secret_value().strip())

    def public_view(self) -> dict:
        """Non-sensitive settings that are safe to expose to the frontend."""
        return {
            "model": self.model,
            "stt_model": self.stt_model,
            "tts_model": self.tts_model,
            "tts_voice": self.tts_voice,
            "openai_configured": self.openai_configured,
            "max_repair_rounds": self.max_repair_rounds,
            "max_files": self.max_files,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    key = os.getenv("OPENAI_API") or os.getenv("OPENAI_API_KEY")
    origins = ["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:3000"]
    if frontend := os.getenv("FRONTEND_URL"):
        origins.append(frontend.rstrip("/"))
    workspaces = Path(os.getenv("CHEF_WORKSPACES_DIR") or PROJECT_DIR / "workspaces")
    return Settings(
        openai_api_key=SecretStr(key) if key else None,
        model=(os.getenv("OPENAI_MODEL") or DEFAULT_MODEL).strip(),
        temperature=_optional_float("OPENAI_TEMPERATURE"),
        stt_model=(os.getenv("OPENAI_STT_MODEL") or DEFAULT_STT_MODEL).strip(),
        tts_model=(os.getenv("OPENAI_TTS_MODEL") or DEFAULT_TTS_MODEL).strip(),
        tts_voice=(os.getenv("OPENAI_TTS_VOICE") or DEFAULT_TTS_VOICE).strip(),
        request_timeout=_float("OPENAI_TIMEOUT", 120.0),
        max_retries=_int("OPENAI_MAX_RETRIES", 4, 0, 10),
        structured_output_attempts=_int("CHEF_STRUCTURED_ATTEMPTS", 3, 1, 6),
        max_repair_rounds=_int("CHEF_MAX_REPAIR_ROUNDS", 2, 0, 5),
        max_files=_int("CHEF_MAX_FILES", 25, 1, 80),
        workspaces_dir=workspaces.resolve(),
        allowed_origins=origins,
    )
