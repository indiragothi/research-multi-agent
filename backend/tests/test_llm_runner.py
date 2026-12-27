from types import SimpleNamespace

import httpx2
import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel

from app.config import Settings
from app.llm.runner import LlmError, LlmRunner
from app.retry import retry_seconds

pytestmark = pytest.mark.anyio


class Answer(BaseModel):
    text: str


def good(text: str) -> dict:
    usage = {"input_tokens": 10, "output_tokens": 5}
    raw = SimpleNamespace(usage_metadata=usage)
    return {"raw": raw, "parsed": Answer(text=text), "parsing_error": None}


BAD = {"raw": SimpleNamespace(usage_metadata=None), "parsed": None, "parsing_error": "bad json"}


class Harness:
    """A runner whose models give prepared answers, in order."""

    def __init__(self, store, answers: dict[str, list]) -> None:
        self.used: list[str] = []
        self.waits: list[float] = []

        def factory(model, schema, settings):
            def reply(_):
                self.used.append(model)
                item = answers[model].pop(0)
                if isinstance(item, Exception):
                    raise item
                return item

            return RunnableLambda(reply)

        async def sleep(seconds: float) -> None:
            self.waits.append(seconds)

        self.runner = LlmRunner(Settings(_env_file=None), store, factory, sleep)

    async def ask(self, user: str = "hi", models: tuple[str, ...] = ("main", "backup")):
        return await self.runner.run(
            step="test", models=list(models), system="s", user=user, schema=Answer
        )


async def test_second_identical_call_uses_the_cache(store) -> None:
    harness = Harness(store, {"main": [good("a")]})
    first, second = await harness.ask(), await harness.ask()
    assert (first.cached, second.cached) == (False, True)
    assert second.output == first.output
    assert len(store.calls) == 1
    assert store.calls[0].tokens_in == 10


async def test_rate_limit_waits_then_retries_the_same_model(store) -> None:
    error = ModelRateLimitError("Please retry in 20s.")
    harness = Harness(store, {"main": [error, good("a")]})
    assert (await harness.ask()).model == "main"
    assert harness.waits == [21]


async def test_daily_limit_goes_to_the_fallback_without_waiting(store) -> None:
    error = ModelRateLimitError("Limit reached on tokens per day (TPD). Try again in 5s")
    harness = Harness(store, {"main": [error], "backup": [good("b")]})
    assert (await harness.ask()).model == "backup"
    assert harness.waits == []


async def test_long_wait_goes_to_the_fallback(store) -> None:
    error = ModelRateLimitError("Please try again in 10m1.5s")
    harness = Harness(store, {"main": [error], "backup": [good("b")]})
    assert (await harness.ask()).model == "backup"


async def test_invalid_output_is_retried_and_still_logged(store) -> None:
    harness = Harness(store, {"main": [BAD, good("a")]})
    assert (await harness.ask()).output.text == "a"
    assert len(store.calls) == 2


async def test_wrong_key_is_not_retried(store) -> None:
    error = ModelAuthenticationError("bad key")
    harness = Harness(store, {"main": [error], "backup": [error]})
    with pytest.raises(LlmError):
        await harness.ask()
    assert harness.used == ["main", "backup"]


async def test_too_long_prompt_is_never_sent_to_groq(store) -> None:
    harness = Harness(store, {"gemini-x": [good("g")]})
    result = await harness.ask("x" * 40_000, ("main", "gemini-x"))
    assert result.model == "gemini-x"
    assert harness.used == ["gemini-x"]


async def test_network_timeout_is_retried(store) -> None:
    harness = Harness(store, {"main": [httpx2.ReadTimeout("slow"), good("a")]})
    assert (await harness.ask()).model == "main"
    assert harness.waits == [2]


def test_retry_seconds() -> None:
    assert retry_seconds("Please retry in 58.108s.") == pytest.approx(59.108)
    assert retry_seconds("Please try again in 1m2.5s. Visit") == pytest.approx(63.5)
    assert retry_seconds("try again in 500ms") == pytest.approx(1.5)
    assert retry_seconds("quota exceeded") is None
