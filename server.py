"""Chef — FastAPI server (multi-user).

Public:        /health, /api/config, /api/auth/register|login|verify-email
Authenticated: /api/auth/me|logout, /api/account/*, /api/projects/*, /api/voice/*, WS /ws
Admin:         /api/admin/*

Authentication is an HttpOnly session cookie; state-changing requests also
carry the per-session CSRF token in ``X-CSRF-Token``. Every project lookup is
scoped to the signed-in user.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

import uvicorn
from fastapi import Depends, FastAPI, File, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from agent.config import get_settings
from agent.errors import ChefError, to_chef_error
from agent.events import now_ms
from agent.runner import MAX_PROMPT_CHARS
from agent.voice import MAX_AUDIO_BYTES, MAX_TTS_CHARS, synthesize, transcribe
from app import account, admin, auth
from app.config import get_app_settings
from app.credentials import resolve_credential
from app.db import get_db, session_scope
from app.deps import SESSION_COOKIE, assert_ready, load_session, require_ready_user
from app.models import User
from app.ratelimit import enforce, prune_expired
from app.runs import (delete_project, execute_run, get_owned_project, prepare_run, project_cards, project_detail,
                      recover_interrupted_runs, slots, workspace_of)
from app.usage import record_usage

logging.basicConfig(level=os.getenv("CHEF_LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s")
for noisy in ("httpx", "openai", "httpcore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger("chef.server")

FRONTEND_DIST = Path(__file__).parent / "frontend" / "dist"


@asynccontextmanager
async def lifespan(_: FastAPI):
    s = get_app_settings()
    if s.env_source != "explicit":
        log.warning("Running in %s mode (%s). Set CHEF_ENV explicitly to silence this.", s.env, s.env_source)
    if not s.encryption_configured:
        log.warning("CHEF_ENCRYPTION_KEY is not set: users cannot save personal API keys.")
    if s.is_production and not s.cookie_secure:
        log.warning("CHEF_COOKIE_SECURE is off in production: session cookies will be sent over plain HTTP.")
    try:
        recovered = await asyncio.to_thread(recover_interrupted_runs, s.single_instance)
        if recovered:
            log.info("Marked %d interrupted run(s) as failed.", recovered)
        await asyncio.to_thread(prune_expired)
    except Exception as exc:  # database down: health reports it; requests fail with a safe error
        log.error("Startup recovery skipped: %s", type(exc).__name__)
    yield


app = FastAPI(title="Chef", version="3.0.0", lifespan=lifespan,
              docs_url=None if get_app_settings().is_production else "/docs", redoc_url=None, openapi_url=None
              if get_app_settings().is_production else "/openapi.json")
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_app_settings().allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type", "X-CSRF-Token"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), microphone=(self)")
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    if get_app_settings().is_production:
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


STATUS_BY_CODE = {
    "unauthenticated": 401, "csrf_failed": 403, "forbidden_origin": 403, "forbidden": 403, "account_disabled": 403,
    "password_change_required": 403, "email_unverified": 403, "last_admin": 409, "not_applicable": 400,
    "not_found": 404, "invalid_project": 400, "invalid_path": 400, "busy": 409, "server_busy": 503,
    "email_taken": 409, "weak_password": 400, "validation_error": 400, "invalid_credentials": 401,
    "account_locked": 423, "registration_closed": 403, "invalid_token": 400,
    "api_key_required": 412, "api_key_invalid": 412, "api_key_rejected": 400, "invalid_key_format": 400,
    "credential_corrupt": 409, "encryption_unavailable": 503,
    "missing_api_key": 503, "auth_failed": 502, "rate_limited": 429, "quota_exceeded": 429,
    "audio_too_large": 413, "unsupported_audio": 415, "empty_audio": 400, "no_speech": 422,
    "empty_text": 400, "invalid_prompt": 400,
}


@app.exception_handler(ChefError)
async def chef_error_handler(_: Request, exc: ChefError):
    return JSONResponse({"error": exc.to_dict()}, status_code=STATUS_BY_CODE.get(exc.code, 500))


@app.exception_handler(RequestValidationError)
async def validation_error_handler(_: Request, exc: RequestValidationError):
    first = exc.errors()[0] if exc.errors() else {}
    field = ".".join(str(p) for p in first.get("loc", [])[1:]) or "request"
    message = str(first.get("msg", "Invalid request.")).removeprefix("Value error, ")
    # Never echo the submitted input back (it may contain a password or key).
    return JSONResponse({"error": {"code": "validation_error", "message": f"{field}: {message}", "retryable": False}},
                        status_code=422)


@app.exception_handler(Exception)
async def unhandled_error_handler(_: Request, exc: Exception):
    log.exception("Unhandled error")
    return JSONResponse({"error": to_chef_error(exc).to_dict()}, status_code=500)


app.include_router(auth.router)
app.include_router(account.router)
app.include_router(admin.router)


# ── Health & config ──────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    def db_ok() -> bool:
        try:
            with session_scope() as db:
                db.execute(text("select 1"))
            return True
        except Exception:
            return False

    ok = await asyncio.to_thread(db_ok)
    return JSONResponse({"status": "ok" if ok else "degraded", "database": ok}, status_code=200 if ok else 503)


@app.get("/api/config")
async def public_config():
    a, s = get_settings(), get_app_settings()
    return {"model": a.model, "stt_model": a.stt_model, "tts_model": a.tts_model, "tts_voice": a.tts_voice,
            "max_repair_rounds": a.max_repair_rounds, "max_files": a.max_files,
            "email_verification": s.email_enabled, "environment": s.env,
            "api_keys_supported": s.encryption_configured}


# ── Projects (owner-scoped) ──────────────────────────────────────────────────
@app.get("/api/projects")
def list_projects(q: str = Query("", max_length=120), user: User = Depends(require_ready_user), db: Session = Depends(get_db)):
    return {"projects": project_cards(db, user, q)}


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, user: User = Depends(require_ready_user), db: Session = Depends(get_db)):
    return project_detail(db, get_owned_project(db, user, project_id))


@app.get("/api/projects/{project_id}/file")
def get_file(project_id: str, path: str = Query(..., max_length=200), user: User = Depends(require_ready_user),
             db: Session = Depends(get_db)):
    project = get_owned_project(db, user, project_id)
    content = workspace_of(project).read_text(path)
    if content is None:
        raise ChefError("not_found", "File not found.")
    return {"path": path, "content": content, "summary": (project.file_summaries or {}).get(path, "")}


@app.get("/api/projects/{project_id}/download")
def download_project(project_id: str, user: User = Depends(require_ready_user), db: Session = Depends(get_db)):
    project = get_owned_project(db, user, project_id)
    data = workspace_of(project).zip_bytes(project.name)
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in project.name).strip("-")[:60] or "project"
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{safe}.zip"', "Cache-Control": "no-store"})


@app.post("/api/projects/{project_id}/reveal")
def reveal_project(project_id: str, request: Request, user: User = Depends(require_ready_user),
                   db: Session = Depends(get_db)):
    """Open the folder in the server's file manager: development only, on the same machine, admins only."""
    host = request.client.host if request.client else ""
    if get_app_settings().is_production or host not in ("127.0.0.1", "::1") or not user.is_admin:
        raise ChefError("forbidden", "Opening folders is only available to an administrator running Chef locally.")
    path = str(workspace_of(get_owned_project(db, user, project_id)).ensure().files_dir)
    if sys.platform.startswith("win"):
        os.startfile(path)  # type: ignore[attr-defined]  # no shell involved
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"opened": True}


@app.delete("/api/projects/{project_id}")
def remove_project(project_id: str, user: User = Depends(require_ready_user),
                   db: Session = Depends(get_db)):
    delete_project(db, get_owned_project(db, user, project_id))
    return {"deleted": project_id}


# ── Voice (uses the caller's resolved credential) ────────────────────────────
@app.post("/api/voice/transcribe")
async def voice_transcribe(audio: UploadFile = File(...),
                           user: User = Depends(require_ready_user), db: Session = Depends(get_db)):
    await asyncio.to_thread(enforce, "voice", f"user:{user.id}")
    credential = resolve_credential(db, user)
    data = await audio.read(MAX_AUDIO_BYTES + 1)
    text_out, usage = await asyncio.to_thread(transcribe, data, audio.filename or "", audio.content_type or "", credential)
    record_usage(db, user_id=user.id, kind="transcription", model=get_settings().stt_model,
                 credential_source=credential.source, **usage)
    return {"text": text_out}


class SpeakRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=MAX_TTS_CHARS * 2)
    voice: Optional[str] = Field(None, max_length=20)


@app.post("/api/voice/speak")
async def voice_speak(body: SpeakRequest, user: User = Depends(require_ready_user),
                      db: Session = Depends(get_db)):
    await asyncio.to_thread(enforce, "voice", f"user:{user.id}")
    credential = resolve_credential(db, user)
    audio = await asyncio.to_thread(synthesize, body.text, credential, body.voice)
    # The speech API reports no token counts; the record counts the request only.
    record_usage(db, user_id=user.id, kind="speech", model=get_settings().tts_model, credential_source=credential.source)
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


# ── Agent run (WebSocket) ────────────────────────────────────────────────────
class RunRequest(BaseModel):
    action: str = "run"
    prompt: str = Field(..., min_length=1, max_length=MAX_PROMPT_CHARS)
    project_id: Optional[str] = Field(None, pattern=r"^[0-9a-fA-F-]{32,36}$")
    max_repair_rounds: Optional[int] = Field(None, ge=0, le=5)
    via_voice: bool = False


@app.websocket("/ws")
async def run_socket(websocket: WebSocket):
    origin = websocket.headers.get("origin")
    if origin and origin.rstrip("/") not in get_app_settings().allowed_origins:
        await websocket.close(code=1008)
        return

    def authenticate() -> Optional[User]:
        with session_scope() as db:
            ctx = load_session(db, websocket.cookies.get(SESSION_COOKIE))
            if ctx is None:
                return None
            db.expunge(ctx.user)
            return ctx.user

    user = await asyncio.to_thread(authenticate)
    await websocket.accept()

    async def send(event: dict) -> bool:
        try:
            await websocket.send_json(event)
            return True
        except Exception:
            return False

    async def fail(code: str, message: str) -> None:
        await send({"type": "error", "ts": now_ms(), "code": code, "message": message, "retryable": False})
        await websocket.close()

    if user is None:
        await fail("unauthenticated", "Please sign in.")
        return
    try:
        request = RunRequest.model_validate(await websocket.receive_json())
    except (ValidationError, ValueError):
        await fail("invalid_request", "Invalid request. Provide a prompt of 1–6000 characters.")
        return
    except WebSocketDisconnect:
        return

    def reserve():
        enforce("run", f"user:{user.id}")
        with session_scope() as db:
            fresh = db.get(User, user.id)
            if fresh is None or not fresh.is_active:
                raise ChefError("unauthenticated", "Please sign in.")
            assert_ready(fresh)
            slots.acquire()
            try:
                return prepare_run(db, fresh, request.prompt, request.project_id, request.via_voice)
            except BaseException:
                slots.release()
                raise

    try:
        prep = await asyncio.to_thread(reserve)
    except ChefError as exc:
        await send({"type": "error", "ts": now_ms(), **exc.to_dict()})
        await websocket.close()
        return
    except Exception as exc:
        log.exception("Could not start run")
        await send({"type": "error", "ts": now_ms(), **to_chef_error(exc).to_dict()})
        await websocket.close()
        return

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict] = asyncio.Queue()
    cancel = threading.Event()

    def sink(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def execute() -> None:
        try:
            execute_run(prep, sink, cancel_event=cancel, max_repair_rounds=request.max_repair_rounds)
        finally:
            slots.release()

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
        # If the client went away mid-run, the worker stops at its next checkpoint and still persists.
        if not worker.done():
            cancel.set()
        listener.cancel()
        try:
            await websocket.close()
        except Exception:
            pass


# ── Frontend (production build) ──────────────────────────────────────────────
if get_app_settings().serve_frontend and FRONTEND_DIST.is_dir():
    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa(full_path: str):
        if full_path.startswith(("api/", "ws")):
            raise ChefError("not_found", "Not found.")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
else:
    @app.get("/", include_in_schema=False)
    async def root():
        return {"service": "Chef", "version": "3.0.0", "status": "running"}


if __name__ == "__main__":
    uvicorn.run("server:app", host=os.getenv("CHEF_HOST", "127.0.0.1"), port=int(os.getenv("CHEF_PORT", "8000")),
                reload=False, proxy_headers=True)
