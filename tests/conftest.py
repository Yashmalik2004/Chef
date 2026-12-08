"""Test fixtures.

IMPORTANT: these tests use a scripted fake in place of OpenAI. They verify the
orchestration, validation, persistence and server plumbing — NOT model quality
or real API connectivity. Real API verification is done separately with
`scripts/verify_openai.py` once OPENAI_API is configured.
"""

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("CHEF_WORKSPACES_DIR", str(tmp_path / "workspaces"))
    monkeypatch.setenv("CHEF_MAX_REPAIR_ROUNDS", "2")
    from agent import config, llm

    config.get_settings.cache_clear()
    llm.get_chat_model.cache_clear()
    llm.get_openai_client.cache_clear()
    yield
    config.get_settings.cache_clear()


@pytest.fixture
def fake_llm(monkeypatch):
    from tests.fakes import ScriptedLLM

    fake = ScriptedLLM()
    monkeypatch.setattr("agent.llm.structured_call", fake)
    return fake
