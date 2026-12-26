"""The verifier inside the full graph, with fakes for models and database."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.llm.runner import LlmError
from tests.test_agent import ALL, World, research, saver  # noqa: F401
from tests.test_retrieval import pytestmark  # noqa: F401


def summary(world: World) -> list[tuple[str, str, bool]]:
    return [(c.text, c.status.value, c.removed) for c in world.result["claims"]]


ORIGINAL = "RAG halved wrong answers in one test."


async def test_supported_claim_stays(saver) -> None:  # noqa: F811
    world = World()
    await research(world, saver, ALL)
    assert summary(world) == [(ORIGINAL, "supported", False)]
    assert world.checked_by == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]


async def test_failed_claim_is_corrected_once_and_the_original_is_kept(saver) -> None:  # noqa: F811
    world = World()
    world.verdicts = ["partial", "supported"]
    await research(world, saver, ALL)
    assert summary(world) == [
        (ORIGINAL, "partial", True),
        (world.rewrite, "supported", False),
    ]
    assert world.result["report"]["first_check"] == {"partial": 1}


async def test_claim_that_fails_twice_is_removed(saver) -> None:  # noqa: F811
    world = World()
    world.verdicts = ["not_supported", "partial"]
    await research(world, saver, ALL)
    assert summary(world) == [(ORIGINAL, "not_supported", True)]
    assert world.steps.count("rewrite") == 1


@pytest.mark.parametrize("answer", [LlmError("quota"), {"verdicts": []}])
async def test_unchecked_claim_is_never_called_supported(saver, answer) -> None:  # noqa: F811
    world = World()
    world.verdicts = [answer]
    await research(world, saver, ALL)
    assert summary(world) == [(ORIGINAL, "unverified", False)]
    assert world.result["limits_hit"] == {"items": ["some claims were not checked"]}


async def test_quote_missing_from_the_page_fails_without_an_llm_call(saver) -> None:  # noqa: F811
    world = World()
    world.page = "The page says something else."
    await research(world, saver, ALL)
    assert summary(world) == [(ORIGINAL, "not_supported", True)]
    assert "verify" not in world.steps


async def test_no_calls_left_means_unverified(saver) -> None:  # noqa: F811
    world = World(calls_used=20)
    await research(world, saver, ALL)
    assert summary(world) == [(ORIGINAL, "unverified", False)]
    assert "verify" not in world.steps


def test_writer_cannot_be_its_own_checker() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, writer_model="same", verifier_model="same")
