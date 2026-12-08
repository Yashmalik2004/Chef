"""FastAPI server tests (fake LLM / mocked OpenAI audio client)."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect


@pytest.fixture
def client():
    import server
    return TestClient(server.app)


def run_ws(client, payload, headers=None):
    events = []
    with client.websocket_connect("/ws", headers=headers or {}) as ws:
        ws.send_json(payload)
        while True:
            try:
                ev = ws.receive_json()
            except WebSocketDisconnect:
                break
            events.append(ev)
            if ev["type"] in ("run_completed", "error"):
                break
    return events


def test_ws_run_streams_real_events_and_persists_project(client, fake_llm):
    events = run_ws(client, {"action": "run", "prompt": "Build an adder"})
    types = [e["type"] for e in events]
    assert types[0] == "run_started" and types[-1] == "run_completed"
    assert "task_completed" in types and "validation_report" in types
    project = events[-1]["project"]
    assert {f["path"] for f in project["files"]} == {"math.js", "app.js", "style.css", "index.html"}

    pid = project["id"]
    listing = client.get("/api/projects").json()["projects"]
    assert listing[0]["id"] == pid and listing[0]["last_status"] == "completed"
    f = client.get(f"/api/projects/{pid}/file", params={"path": "app.js"}).json()
    assert "add(2, 3)" in f["content"]
    zipped = client.get(f"/api/projects/{pid}/download")
    assert zipped.status_code == 200 and zipped.content[:2] == b"PK"

    # Follow-up on the same project goes through the same pipeline in modify mode.
    events2 = run_ws(client, {"action": "run", "prompt": "Tweak styles", "project_id": pid})
    assert events2[0]["mode"] == "modify"


def test_ws_rejects_invalid_requests(client):
    events = run_ws(client, {"action": "run", "prompt": ""})
    assert events[0]["type"] == "error" and events[0]["code"] == "invalid_request"
    events = run_ws(client, {"action": "run", "prompt": "x", "project_id": "../../etc"})
    assert events[0]["code"] == "invalid_request"


def test_ws_rejects_foreign_origin(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()


def test_unknown_project_and_traversal(client):
    assert client.get("/api/projects/0123456789ab").status_code == 404
    assert client.get("/api/projects/not-an-id").status_code == 400
    from agent.workspace import Workspace
    ws = Workspace.create()
    r = client.get(f"/api/projects/{ws.id}/file", params={"path": "../project.json"})
    assert r.status_code == 400 and "Traceback" not in r.text


def test_config_never_exposes_key(client, monkeypatch):
    monkeypatch.setenv("OPENAI_API", "sk-test-secret-value-123456")
    from agent import config
    config.get_settings.cache_clear()
    import server
    monkeypatch.setattr(server, "settings", config.get_settings())
    body = client.get("/api/config").text
    assert "sk-test" not in body and '"openai_configured":true' in body


def test_delete_project(client):
    from agent.workspace import Workspace
    ws = Workspace.create()
    assert client.delete(f"/api/projects/{ws.id}").status_code == 200
    assert client.get(f"/api/projects/{ws.id}").status_code == 404


class FakeAudio:
    def __init__(self):
        self.transcriptions = self
        self.speech = self
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        if "file" in kwargs:
            return type("T", (), {"text": "  build a pomodoro timer  "})()
        return type("S", (), {"read": lambda self: b"ID3fake-mp3"})()


def test_voice_endpoints(client, monkeypatch):
    fake = type("C", (), {})()
    fake.audio = FakeAudio()
    monkeypatch.setattr("agent.voice.get_openai_client", lambda: fake)

    r = client.post("/api/voice/transcribe", files={"audio": ("rec.webm", b"\x1aE\xdf\xa3data", "audio/webm")})
    assert r.status_code == 200 and r.json() == {"text": "build a pomodoro timer"}
    assert fake.audio.kwargs["file"][0] == "speech.webm"

    r = client.post("/api/voice/transcribe", files={"audio": ("x.exe", b"MZ", "application/octet-stream")})
    assert r.status_code == 415

    r = client.post("/api/voice/speak", json={"text": "Your project is ready", "voice": "nova"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg" and r.content.startswith(b"ID3")
    assert fake.audio.kwargs["voice"] == "nova"


def test_voice_without_key(client, monkeypatch):
    monkeypatch.delenv("OPENAI_API", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from agent import config, llm
    config.get_settings.cache_clear(); llm.get_openai_client.cache_clear()
    r = client.post("/api/voice/transcribe", files={"audio": ("rec.webm", b"data", "audio/webm")})
    assert r.status_code == 503 and r.json()["error"]["code"] == "missing_api_key"
