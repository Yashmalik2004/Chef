"""Chef AI 2.0 — FastAPI server.

* ``WS  /ws``                       run the agent workflow and stream real execution events
* ``GET /api/config``               public (non-secret) runtime configuration
* ``GET /api/projects``             project history
* ``GET /api/projects/{id}``        project detail (plan, runs, files)
* ``GET /api/projects/{id}/file``   file content
* ``GET /api/projects/{id}/download`` ZIP of the project
* ``POST /api/projects/{id}/reveal``  open the folder in the OS file manager (localhost only)
* ``DELETE /api/projects/{id}``
* ``POST /api/voice/transcribe``    speech → text
* ``POST /api/voice/speak``         text → speech (mp3)
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import threading
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError

from agent.config import get_settings
from agent.errors import ChefError, to_chef_error
from agent.events import now_ms
from agent.runner import MAX_PROMPT_CHARS, run_chef
from agent.voice import MAX_AUDIO_BYTES, MAX_TTS_CHARS, synthesize, transcribe
from agent.workspace import Workspace

logging.basicConfig(level=os.getenv("CHEF_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
for noisy in ("httpx", "openai", "httpcore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("chef.server")

settings = get_settings()
app = FastAPI(title="Chef AI", version="2.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)

STATUS_BY_CODE = {
    "not_found": 404, "invalid_project": 400, "invalid_path": 400, "busy": 409,
    "missing_api_key": 503, "auth_failed": 502, "rate_limited": 429, "quota_exceeded": 429,
    "audio_too_large": 413, "unsupported_audio": 415, "empty_audio": 400, "no_speech": 422,
    "empty_text": 400, "forbidden": 403,
}


@app.exception_handler(ChefError)
async def chef_error_handler(_: Request, exc: ChefError):
    return JSONResponse({"error": exc.to_dict()}, status_code=STATUS_BY_CODE.get(exc.code, 500))


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception):
    log.exception("Unhandled error")
    return JSONResponse({"error": to_chef_error(exc).to_dict()}, status_code=500)


# ── Health & config ──────────────────────────────────────────────────────────
@app.get("/")
async def root():
    return {"service": "Chef AI", "version": "2.0.0", "status": "running"}


@app.get("/health")
async def health():
    return {"status": "ok", "openai_configured": settings.openai_configured}


@app.get("/api/config")
async def config():
    return settings.public_view()


# ── Projects ─────────────────────────────────────────────────────────────────
@app.get("/api/projects")
async def list_projects():
    return {"projects": [m.card() for m in Workspace.list_all()]}


@app.get("/api/projects/{project_id}")
async def get_project(project_id: str):
    return Workspace.open(project_id).detail()


@app.get("/api/projects/{project_id}/file")
async def get_file(project_id: str, path: str = Query(..., max_length=200)):
    ws = Workspace.open(project_id)
    content = ws.read_text(path)
    if content is None:
        raise ChefError("not_found", "File not found.")
    return {"path": path, "content": content, "summary": ws.meta.file_summaries.get(path, "")}


@app.get("/api/projects/{project_id}/download")
async def download_project(project_id: str):
    ws = Workspace.open(project_id)
    data = await asyncio.to_thread(ws.zip_bytes)
    safe_name = "".join(c if c.isalnum() or c in "-_" else "-" for c in ws.meta.name).strip("-")[:60] or ws.id
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{safe_name}.zip"'})


@app.post("/api/projects/{project_id}/reveal")
async def reveal_project(project_id: str, request: Request):
    """Open the project folder in the local file manager. Only for requests from this machine."""
    if not request.client or request.client.host not in ("127.0.0.1", "::1", "localhost"):
        raise ChefError("forbidden", "Opening folders is only available when Chef runs locally.")
    ws = Workspace.open(project_id)
    path = str(ws.files_dir)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]  # opens Explorer; no shell involved
    else:
        opener = "open" if sys.platform == "darwin" else "xdg-open"
        subprocess.Popen([opener, path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"opened": True, "path": path}


@app.delete("/api/projects/{project_id}")
async def delete_project(project_id: str):
    ws = Workspace.open(project_id)
    lock = ws.lock()
    if not lock.acquire(blocking=False):
        raise ChefError("busy", "This project has a run in progress.")
    try:
        await asyncio.to_thread(ws.delete)
    finally:
        lock.release()
    return {"deleted": project_id}


# ── Voice ────────────────────────────────────────────────────────────────────
@app.post("/api/voice/transcribe")
async def voice_transcribe(audio: UploadFile = File(...)):
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    text = await asyncio.to_thread(transcribe, data, audio.filename or "", audio.content_type or "")
    return {"text": text}


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_TTS_CHARS * 2)
    voice: Optional[str] = Field(None, max_length=20)


@app.post("/api/voice/speak")
async def voice_speak(body: SpeakRequest):
    audio = await asyncio.to_thread(synthesize, body.text, body.voice)
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


# ── Agent run (WebSocket) ────────────────────────────────────────────────────
class RunRequest(BaseModel):
    action: str = "run"
    prompt: str = Field(..., min_length=1, max_length=MAX_PROMPT_CHARS)
    project_id: Optional[str] = Field(None, pattern=r"^[a-f0-9]{12}$")
    max_repair_rounds: Optional[int] = Field(None, ge=0, le=5)


def _origin_allowed(origin: Optional[str]) -> bool:
    # Browsers always send Origin; non-browser clients (CLI, tests) may omit it.
    return origin is None or origin.rstrip("/") in settings.allowed_origins


@app.websocket("/ws")
async def run_socket(websocket: WebSocket):
    if not _origin_allowed(websocket.headers.get("origin")):
        await websocket.close(code=1008)
        return
    await websocket.accept()

    async def send(event: dict) -> bool:
        try:
            await websocket.send_json(event)
            return True
        except Exception:
            return False

    try:
        request = RunRequest.model_validate(await websocket.receive_json())
    except (ValidationError, ValueError):
        await send({"type": "error", "ts": now_ms(), "code": "invalid_request",
                    "message": "Invalid request. Provide a prompt of 1–6000 characters.", "retryable": False})
        await websocket.close()
        return
    except WebSocketDisconnect:
        return

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()
    cancel = threading.Event()

    def sink(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def execute() -> None:
        try:
            run_chef(request.prompt, project_id=request.project_id, on_event=sink,
                     cancel_event=cancel, max_repair_rounds=request.max_repair_rounds)
        except ChefError as exc:  # raised before the run started (busy, not found, …)
            sink({"type": "error", "ts": now_ms(), **exc.to_dict()})
        except Exception as exc:  # pragma: no cover - defensive
            log.exception("Run crashed")
            sink({"type": "error", "ts": now_ms(), **to_chef_error(exc).to_dict()})

    async def listen_for_cancel() -> None:
        try:
            while True:
                msg = await websocket.receive_json()
                if isinstance(msg, dict) and msg.get("action") == "cancel":
                    cancel.set()
        except Exception:  # disconnect or malformed message
            cancel.set()

    worker = loop.run_in_executor(None, execute)
    listener = asyncio.create_task(listen_for_cancel())
    next_heartbeat = loop.time() + 10
    try:
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                if worker.done() and queue.empty():
                    break
                if loop.time() >= next_heartbeat:
                    next_heartbeat = loop.time() + 10
                    if not await send({"type": "heartbeat", "ts": now_ms()}):
                        cancel.set()
                continue
            if not await send(event):
                cancel.set()
    finally:
        # If the client went away mid-run, the worker stops at its next checkpoint.
        if not worker.done():
            cancel.set()
        listener.cancel()
        try:
            await websocket.close()
        except Exception:
            pass


if __name__ == "__main__":
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=False)
