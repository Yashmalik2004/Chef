"""Error types and sanitisation.

Internal exceptions are converted into ``ChefError`` instances whose
``message`` is safe to show to users: no tracebacks, no request payloads,
no credentials.
"""

from __future__ import annotations

import re

import openai

_SECRET_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)(api[_-]?key|authorization|bearer)\s*[:=]\s*\S+"),
]


def redact(text: str) -> str:
    """Remove anything that looks like a credential from ``text``."""
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub("[redacted]", text)
    return text


class ChefError(Exception):
    """An error whose message is safe to display to the end user."""

    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


class RunCancelled(ChefError):
    def __init__(self) -> None:
        super().__init__("cancelled", "The run was cancelled.")


def to_chef_error(exc: BaseException) -> ChefError:
    """Map any exception to a user-safe ``ChefError``."""
    if isinstance(exc, ChefError):
        return exc
    if isinstance(exc, openai.AuthenticationError):
        # Shown to end users: never name server settings or files here.
        return ChefError("auth_failed", "OpenAI rejected the API key. If you use your own key, update it in Settings.")
    if isinstance(exc, openai.PermissionDeniedError):
        return ChefError("permission_denied", "The OpenAI key does not have access to the configured model.")
    if isinstance(exc, openai.NotFoundError):
        return ChefError("model_not_found", "The configured OpenAI model was not found. Check OPENAI_MODEL.")
    if isinstance(exc, openai.RateLimitError):
        body = getattr(exc, "body", None) or {}
        code = body.get("code") if isinstance(body, dict) else None
        if code == "insufficient_quota":
            return ChefError("quota_exceeded", "The OpenAI account has run out of quota.")
        return ChefError("rate_limited", "OpenAI rate limit reached. Please retry shortly.", retryable=True)
    if isinstance(exc, (openai.APITimeoutError, openai.APIConnectionError)):
        return ChefError("network", "Could not reach OpenAI. Check your network connection.", retryable=True)
    if isinstance(exc, openai.BadRequestError):
        return ChefError("bad_request", "OpenAI rejected the request: " + redact(str(getattr(exc, "message", "")))[:240])
    if isinstance(exc, openai.InternalServerError):
        return ChefError("upstream_error", "OpenAI returned a server error. Please retry.", retryable=True)
    if type(exc).__name__ == "GraphRecursionError":
        return ChefError("recursion_limit", "The workflow exceeded its step budget and was stopped.")
    return ChefError("internal_error", "An unexpected internal error occurred. See server logs for details.")
