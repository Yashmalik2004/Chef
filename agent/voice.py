"""Speech-to-text and text-to-speech through OpenAI's audio API.

The browser records audio and sends it to the backend; credentials never
leave the server.
"""

from __future__ import annotations

import logging

from agent.config import get_settings
from agent.errors import ChefError, to_chef_error
from agent.llm import Credential, openai_client

log = logging.getLogger("chef.voice")

MAX_AUDIO_BYTES = 20 * 1024 * 1024  # OpenAI accepts up to 25 MB
MAX_TTS_CHARS = 1500
ALLOWED_AUDIO = {"webm", "ogg", "wav", "mp3", "mp4", "m4a", "mpeg", "mpga", "flac"}
TTS_VOICES = {"alloy", "ash", "ballad", "coral", "echo", "fable", "nova", "onyx", "sage", "shimmer", "verse"}

TRANSCRIBE_PROMPT = (
    "A developer is describing software to build: apps, APIs, websites, CLIs. "
    "Expect technical terms such as React, FastAPI, Flask, Node.js, TypeScript, SQLite, REST, CSS, HTML, JSON."
)


def _extension(filename: str, content_type: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext in ALLOWED_AUDIO:
        return ext
    subtype = content_type.split("/")[-1].split(";")[0].strip().lower()
    if subtype in ALLOWED_AUDIO:
        return subtype
    raise ChefError("unsupported_audio", "Unsupported audio format.")


def transcribe(audio: bytes, filename: str, content_type: str, credential: Credential) -> tuple[str, dict]:
    """Returns (text, usage) where usage holds token counts when the API reports them."""
    if not audio:
        raise ChefError("empty_audio", "No audio was received.")
    if len(audio) > MAX_AUDIO_BYTES:
        raise ChefError("audio_too_large", "The recording is too long. Keep it under a few minutes.")
    ext = _extension(filename or "", content_type or "")
    try:
        result = openai_client(credential).audio.transcriptions.create(
            model=get_settings().stt_model,
            file=(f"speech.{ext}", audio),
            prompt=TRANSCRIBE_PROMPT,
            response_format="json",
        )
    except Exception as exc:
        err = to_chef_error(exc)
        log.warning("Transcription failed: %s", err.code)
        raise err from None
    text = (getattr(result, "text", "") or "").strip()
    if not text:
        raise ChefError("no_speech", "No speech was detected in the recording.")
    usage = getattr(result, "usage", None)
    tokens = {
        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
        "output_tokens": int(getattr(usage, "output_tokens", 0) or 0),
    }
    return text, tokens


def synthesize(text: str, credential: Credential, voice: str | None = None) -> bytes:
    text = (text or "").strip()
    if not text:
        raise ChefError("empty_text", "Nothing to speak.")
    settings = get_settings()
    chosen = (voice or settings.tts_voice).lower()
    if chosen not in TTS_VOICES:
        chosen = settings.tts_voice
    try:
        response = openai_client(credential).audio.speech.create(
            model=settings.tts_model,
            voice=chosen,
            input=text[:MAX_TTS_CHARS],
            response_format="mp3",
        )
        return response.read()
    except Exception as exc:
        err = to_chef_error(exc)
        log.warning("Speech synthesis failed: %s", err.code)
        raise err from None
