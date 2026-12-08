"""Centralised OpenAI access for every agent.

* One ``ChatOpenAI`` instance, configured from ``agent.config``.
* ``structured_call`` returns a validated Pydantic object. It retries transient
  API failures with exponential backoff and jitter, and re-prompts the model
  with concrete feedback when the output fails parsing or semantic validation.
* Every attempt publishes ``llm_call`` / ``llm_retry`` events with real token
  usage so the UI can show what each agent actually did.
"""

from __future__ import annotations

import logging
import time
import warnings
from dataclasses import dataclass
from typing import Callable, Literal, Sequence, TypeVar

import openai
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, convert_to_messages
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, SecretStr
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from agent.config import get_settings
from agent.errors import ChefError
from agent.events import check_cancelled, emit, run_context

log = logging.getLogger("chef.llm")

# include_raw=True makes LangChain serialise the parsed model through a field typed
# as None, which only produces a harmless (but noisy) Pydantic warning.
warnings.filterwarnings("ignore", message="Pydantic serializer warnings", category=UserWarning)

T = TypeVar("T", bound=BaseModel)
SemanticValidator = Callable[[T], list[str]]


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, openai.RateLimitError):
        body = getattr(exc, "body", None) or {}
        return not (isinstance(body, dict) and body.get("code") == "insufficient_quota")
    return isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError, openai.InternalServerError))


@dataclass(frozen=True)
class Credential:
    """The OpenAI key a run uses and where it came from ("platform" or "user").

    Built only by the backend (``app.credentials.resolve_credential``) from the
    authenticated user's role; never from request input.
    """

    api_key: SecretStr
    source: Literal["platform", "user"]

    def __repr__(self) -> str:  # never leak the key through logs or tracebacks
        return f"Credential(source={self.source!r}, api_key=**********)"


def platform_credential() -> Credential:
    """The server-wide key from OPENAI_API. Callers must check the user is an admin."""
    settings = get_settings()
    if not settings.openai_configured:
        raise ChefError("missing_api_key", "The platform OpenAI key (OPENAI_API) is not configured on the server.")
    return Credential(api_key=settings.openai_api_key, source="platform")


def build_chat_model(credential: Credential) -> ChatOpenAI:
    """A chat model bound to one credential. Created per run, never shared between users."""
    settings = get_settings()
    kwargs: dict = {
        "model": settings.model,
        "api_key": credential.api_key,
        "timeout": settings.request_timeout,
        # Retries are handled below so they are observable and use jittered backoff.
        "max_retries": 0,
    }
    if settings.temperature is not None:
        kwargs["temperature"] = settings.temperature
    return ChatOpenAI(**kwargs)


def openai_client(credential: Credential) -> openai.OpenAI:
    """Raw OpenAI client (audio endpoints, key validation) for one credential."""
    settings = get_settings()
    return openai.OpenAI(
        api_key=credential.api_key.get_secret_value(),
        timeout=settings.request_timeout,
        max_retries=settings.max_retries,
    )


def get_chat_model():
    """The chat model bound to the current run (set by the runner in the graph config)."""
    model = run_context("chat_model")
    if model is None:
        raise ChefError("internal_error", "No model credential is bound to this run.")
    return model


def _invoke_with_backoff(runnable, messages: Sequence[BaseMessage], agent: str):
    settings = get_settings()

    def before_sleep(state: RetryCallState) -> None:
        exc = state.outcome.exception() if state.outcome else None
        delay = round(state.next_action.sleep, 1) if state.next_action else 0
        log.warning("%s: transient OpenAI error (%s); retry %d in %.1fs",
                    agent, type(exc).__name__, state.attempt_number, delay)
        emit("llm_retry", agent=agent, attempt=state.attempt_number,
             reason=type(exc).__name__, delay_s=delay)

    retrying = Retrying(
        retry=retry_if_exception(_is_transient),
        stop=stop_after_attempt(settings.max_retries + 1),
        wait=wait_exponential_jitter(initial=1, max=30, jitter=1),
        before_sleep=before_sleep,
        reraise=True,
    )
    for attempt in retrying:
        with attempt:
            check_cancelled()
            return runnable.invoke(list(messages))
    raise AssertionError("unreachable")


def structured_call(
    schema: type[T],
    messages: Sequence[BaseMessage | tuple[str, str]],
    *,
    agent: str,
    validate: SemanticValidator | None = None,
) -> T:
    """Call the model and return an instance of ``schema``.

    ``validate`` may return a list of problems; if non-empty the model is asked
    to correct its output (up to ``CHEF_STRUCTURED_ATTEMPTS`` attempts).
    """
    settings = get_settings()
    runnable = get_chat_model().with_structured_output(schema, method="json_schema", include_raw=True)
    convo: list[BaseMessage] = list(convert_to_messages(list(messages)))
    last_problems: list[str] = []

    for attempt in range(1, settings.structured_output_attempts + 1):
        started = time.perf_counter()
        result = _invoke_with_backoff(runnable, convo, agent)
        raw: AIMessage | None = result.get("raw")
        parsed = result.get("parsed")
        usage = (getattr(raw, "usage_metadata", None) or {}) if raw else {}
        emit(
            "llm_call",
            agent=agent,
            model=get_settings().model,
            attempt=attempt,
            duration_ms=int((time.perf_counter() - started) * 1000),
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
        )

        if result.get("parsing_error") is not None or parsed is None:
            refusal = (raw.additional_kwargs.get("refusal") if raw else None)
            if refusal:
                raise ChefError("refused", f"The model declined the {agent} task: {str(refusal)[:200]}")
            last_problems = ["The response could not be parsed into the required JSON schema."]
        else:
            last_problems = validate(parsed) if validate else []
            if not last_problems:
                return parsed

        log.info("%s: output rejected on attempt %d: %s", agent, attempt, last_problems)
        emit("validation_feedback", agent=agent, attempt=attempt, problems=last_problems[:6])
        if raw is not None and raw.content:
            convo.append(AIMessage(content=raw.content))
        convo.append(HumanMessage(content=(
            "Your previous output was rejected for these reasons:\n- "
            + "\n- ".join(last_problems)
            + "\nReturn a corrected, complete output that satisfies every rule."
        )))

    raise ChefError(
        "invalid_output",
        f"The {agent} could not produce a valid result after {settings.structured_output_attempts} attempts: "
        + "; ".join(last_problems)[:300],
    )
