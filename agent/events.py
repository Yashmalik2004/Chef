"""Real-time execution events.

Nodes publish events through LangGraph's custom stream channel
(``get_stream_writer``). The runner consumes the graph with
``stream_mode=["custom", "updates"]`` and forwards these events to clients,
so everything the UI shows is driven by actual graph execution.
"""

from __future__ import annotations

import threading
import time
from typing import Any

from langgraph.config import get_config, get_stream_writer

from agent.errors import RunCancelled


def now_ms() -> int:
    return int(time.time() * 1000)


def emit(event_type: str, **data: Any) -> None:
    """Publish an event to the current graph stream (no-op outside a run)."""
    try:
        writer = get_stream_writer()
    except Exception:  # not executing inside a graph run
        return
    writer({"type": event_type, "ts": now_ms(), **data})


def _configurable() -> dict:
    try:
        return get_config().get("configurable", {})
    except Exception:
        return {}


def run_context(key: str, default: Any = None) -> Any:
    """Read a per-run object (workspace, cancel flag, options) from the graph config."""
    return _configurable().get(key, default)


def check_cancelled() -> None:
    event: threading.Event | None = run_context("cancel_event")
    if event is not None and event.is_set():
        raise RunCancelled()
