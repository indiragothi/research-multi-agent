"""Call an LLM with cache, retries, a fallback model and a call log."""

import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

import groq
from langchain_core.exceptions import ModelError, ModelRateLimitError
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from app.config import Settings
from app.database.store import CallRecord, Store
from app.llm.clients import is_gemini, structured_model

logger = logging.getLogger(__name__)

ModelFactory = Callable[[str, type[BaseModel], Settings], Runnable]


class LlmError(Exception):
    """No model gave a usable answer."""


class InvalidOutputError(Exception):
    """The model's answer does not match the schema."""


@dataclass(frozen=True)
class LlmResult[T: BaseModel]:
    output: T
    model: str
    cached: bool
    tokens_in: int = 0
    tokens_out: int = 0


class LlmRunner:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        model_factory: ModelFactory = structured_model,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._store = store
        self._model_factory = model_factory
        self._sleep = sleep

    async def run[T: BaseModel](
        self,
        *,
        step: str,
        models: list[str],
        system: str,
        user: str,
        schema: type[T],
        run_id: uuid.UUID | None = None,
    ) -> LlmResult[T]:
        """Try the models in order. The first is the main one, the rest are fallbacks."""
        problems = []
        for model in models:
            key = cache_key(model, system, user, schema)
            cached = await self._store.get_cached(key)
            if cached is not None:
                return LlmResult(schema.model_validate(cached), model, cached=True)
            if self._too_long_for_groq(model, system + user):
                problems.append(f"{model}: prompt too long")
                continue
            try:
                result = await self._call_with_retries(step, model, system, user, schema, run_id)
            except LlmError as error:
                logger.warning("%s failed on %s: %s", step, model, error)
                problems.append(f"{model}: {error}")
                continue
            await self._store.set_cached(key, result.output.model_dump(mode="json"))
            return result
        raise LlmError("; ".join(problems))

    def _too_long_for_groq(self, model: str, prompt: str) -> bool:
        # Groq refuses a request larger than its limit per minute. English text has about
        # 4 characters per token; 3.5 leaves some room.
        tokens = len(prompt) / 3.5 + self._settings.max_output_tokens
        return not is_gemini(model) and tokens > self._settings.groq_max_request_tokens

    async def _call_with_retries[T: BaseModel](
        self,
        step: str,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        run_id: uuid.UUID | None,
    ) -> LlmResult[T]:
        runnable = self._model_factory(model, schema, self._settings)
        attempts = self._settings.llm_max_attempts
        for attempt in range(1, attempts + 1):
            started = time.monotonic()
            try:
                answer = await runnable.ainvoke([("system", system), ("human", user)])
                usage = getattr(answer["raw"], "usage_metadata", None) or {}
                tokens_in = usage.get("input_tokens", 0)
                tokens_out = usage.get("output_tokens", 0)
                await self._store.log_call(
                    CallRecord(
                        step=step,
                        model=model,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                        latency_seconds=time.monotonic() - started,
                        run_id=run_id,
                    )
                )
                if answer["parsed"] is None:
                    raise InvalidOutputError(str(answer["parsing_error"])[:300])
                return LlmResult(answer["parsed"], model, False, tokens_in, tokens_out)
            except (InvalidOutputError, ModelError, groq.APIError) as error:
                wait = wait_before_retry(error, attempt)
                can_wait = wait is not None and wait <= self._settings.llm_max_wait_seconds
                if attempt == attempts or not can_wait:
                    raise LlmError(f"{type(error).__name__}: {str(error)[:300]}") from error
                await self._sleep(wait)
        raise AssertionError("unreachable")


def cache_key(model: str, system: str, user: str, schema: type[BaseModel]) -> str:
    content = json.dumps([model, system, user, schema.model_json_schema()], sort_keys=True)
    return "llm:" + hashlib.sha256(content.encode()).hexdigest()


def wait_before_retry(error: Exception, attempt: int) -> float | None:
    """Seconds to wait, or None if trying the same model again is pointless."""
    message = str(error)
    if isinstance(error, ModelRateLimitError | groq.RateLimitError):
        # The daily limit does not come back soon, so go to the fallback model.
        if re.search(r"per ?day|\(TPD\)|\(RPD\)", message, re.IGNORECASE):
            return None
        return retry_seconds(message) or 10 * attempt
    if isinstance(error, InvalidOutputError):
        return 0
    if isinstance(error, groq.APIStatusError):
        if "json_validate_failed" in message:
            return 0
        return 2**attempt if error.status_code >= 500 else None
    if isinstance(error, ModelError):
        return 2**attempt if error.is_retryable else None
    return 2**attempt  # connection problems and timeouts


def retry_seconds(message: str) -> float | None:
    """Read "retry in 58.1s" (Gemini) or "try again in 1m2.5s" (Groq), plus one second."""
    found = re.search(r"(?:retry|try again) in (?:(\d+)m)?([\d.]+)(ms|s)", message)
    if found is None:
        return None
    minutes, amount, unit = found.groups()
    seconds = float(amount.rstrip(".")) / (1000 if unit == "ms" else 1)
    return int(minutes or 0) * 60 + seconds + 1
