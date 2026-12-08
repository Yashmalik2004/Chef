"""Server plumbing: WebSocket runs, project endpoints, voice, config, health (fake LLM / mocked audio client)."""

import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import new_client, run_ws


def test_ws_run_streams_real_events_and_persists_project(user_client, fake_llm):
    events = run_ws(user_client, {"action": "run", "prompt": "Build an adder"})
    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "run_completed"
    assert "task_completed" in types and "validation_report" in types
    project = events[-1]["project"]
    assert {f["path"] for f in project["files"]} == {"math.js", "app.js", "style.css", "index.html"}

    pid = project["id"]
    listing = user_client.get("/api/projects").json()["projects"]
    assert listing[0]["id"] == pid and listing[0]["last_status"] == "completed" and listing[0]["run_count"] == 1
    assert user_client.get("/api/projects", params={"q": "add"}).json()["projects"][0]["id"] == pid
    assert user_client.get("/api/projects", params={"q": "zzz"}).json()["projects"] == []
    f = user_client.get(f"/api/projects/{pid}/file", params={"path": "app.js"}).json()
    assert "add(2, 3)" in f["content"]
    zipped = user_client.get(f"/api/projects/{pid}/download")
    assert zipped.status_code == 200 and zipped.content[:2] == b"PK"

    events2 = run_ws(user_client, {"action": "run", "prompt": "Tweak styles", "project_id": pid})
    assert events2[0]["mode"] == "modify"
    assert len(events2[-1]["project"]["runs"]) == 2


def test_ws_rejects_invalid_requests(user_client):
    events = run_ws(user_client, {"action": "run", "prompt": ""})
    assert events[0]["type"] == "error" and events[0]["code"] == "invalid_request"
    events = run_ws(user_client, {"action": "run", "prompt": "x", "project_id": "../../etc"})
    assert events[0]["code"] == "invalid_request"


def test_ws_rejects_foreign_origin(user_client):
    with pytest.raises(WebSocketDisconnect):
        with user_client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_unknown_project_and_bad_ids(user_client):
    assert user_client.get("/api/projects/00000000-0000-0000-0000-000000000000").status_code == 404
    assert user_client.get("/api/projects/not-an-id").status_code == 404


def test_delete_project(user_client, fake_llm, tmp_path):
    pid = run_ws(user_client, {"prompt": "Build an adder"})[-1]["project"]["id"]
    assert user_client.delete(f"/api/projects/{pid}").status_code == 200
    assert user_client.get(f"/api/projects/{pid}").status_code == 404
    assert not any((tmp_path / "workspaces").rglob("app.js"))


def test_config_and_health_are_public_and_safe():
    c = new_client()
    body = c.get("/api/config").text
    assert "sk-" not in body and "gpt-test" in body
    assert c.get("/health").json() == {"status": "ok", "database": True}


class FakeAudio:
    def __init__(self):
        self.transcriptions = self
        self.speech = self
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if "file" in kwargs:
            usage = type("U", (), {"input_tokens": 12, "output_tokens": 4})()
            return type("T", (), {"text": "  build a pomodoro timer  ", "usage": usage})()
        return type("S", (), {"read": lambda self: b"ID3fake-mp3"})()


def test_voice_endpoints_use_the_callers_key(user_client, monkeypatch):
    fake = type("C", (), {})()
    fake.audio = FakeAudio()
    used = []
    monkeypatch.setattr("agent.voice.openai_client", lambda cred: used.append(cred) or fake)

    r = user_client.post("/api/voice/transcribe", files={"audio": ("rec.webm", b"\x1aE\xdf\xa3data", "audio/webm")})
    assert r.status_code == 200 and r.json() == {"text": "build a pomodoro timer"}
    assert fake.audio.kwargs["file"][0] == "speech.webm"
    assert used[-1].source == "user"

    r = user_client.post("/api/voice/transcribe", files={"audio": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415

    r = user_client.post("/api/voice/speak", json={"text": "Your project is ready", "voice": "nova"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert fake.audio.kwargs["voice"] == "nova"

    from sqlalchemy import select

    from app.db import session_scope
    from app.models import UsageRecord
    with session_scope() as db:
        kinds = {(u.kind, u.credential_source, u.input_tokens) for u in db.scalars(select(UsageRecord))}
    assert ("transcription", "user", 12) in kinds and ("speech", "user", 0) in kinds


def test_security_headers(user_client):
    r = user_client.get("/api/projects")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["cache-control"] == "no-store"
