"""Answer the test questions with the baseline and with the agent, and save the answers.

Usage: uv run python -m evals.run [question ids...] [--max-embeddings 800]

Finished questions are skipped, so the command can be stopped and repeated on another day.
"""

import argparse
import logging
import re
import sys
import time
import uuid
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import func, select

from app.agent.schemas import Claim, Evidence
from app.agent.service import ResearchService, research_service
from app.config import Settings, get_settings
from app.database.models import Chunk, ResearchRun, Source
from app.database.session import get_session_factory
from app.database.store import DatabaseStore
from app.llm.prices import cost_usd
from app.llm.runner import LlmRunner
from app.retrieval.search import Search
from app.runtime import run
from app.verification.quote import find_quote
from evals import baseline
from evals.cases import Answer, Question, answer_path, questions, save


class NoCache(DatabaseStore):
    """Real calls only. A cached answer would make time and cost look too good."""

    async def get_cached(self, key: str) -> dict[str, Any] | None:
        return None


async def embeddings_used_today() -> int:
    """Google resets the daily quota at midnight Pacific time."""
    now = datetime.now(ZoneInfo("America/Los_Angeles"))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    query = select(func.count(Chunk.id)).join(Source).where(Source.fetched_at >= midnight)
    async with get_session_factory()() as session:
        return await session.scalar(query)


def is_real(quote: str, text: str) -> bool:
    """Also accepts a quote shortened with dots, if every part of it is in the text.

    The agent cannot make this mistake, so a stricter rule would be unfair to the baseline.
    """
    parts = [part.strip(" .,;:") for part in re.split(r"\.{3}|\u2026", quote)]
    parts = [part for part in parts if part]
    return bool(parts) and all(find_quote(text, part, min_chars=1) for part in parts)


async def run_baseline(question: Question, settings: Settings, api: httpx.AsyncClient) -> Answer:
    store = NoCache(get_session_factory())
    started = time.monotonic()
    result, sources = await baseline.answer(
        question.question,
        Search(settings, store, api),
        LlmRunner(settings, store),
        [settings.writer_model, settings.fallback_model],
    )
    seconds = time.monotonic() - started
    claims = []
    for item in result.output.claims:
        evidence = []
        if 1 <= item.source <= len(sources):
            source = sources[item.source - 1]
            if is_real(item.quote, source.snippet):
                evidence = [
                    Evidence(
                        sub_question=0,
                        source_id=uuid.uuid4(),
                        url=source.url,
                        title=source.title,
                        quote=item.quote,
                        context=source.snippet[:1500],
                        point="",
                    )
                ]
        # Keep a refused quote, so that a person can check the decision.
        reason = None if evidence else f"quote not found: {item.quote}"
        claims.append(Claim(sub_question=0, text=item.text, evidence=evidence, reason=reason))
    return Answer(
        question_id=question.id,
        system="baseline",
        claims=claims,
        seconds=round(seconds, 1),
        tokens=result.tokens_in + result.tokens_out,
        cost_usd=cost_usd(result.model, result.tokens_in, result.tokens_out),
    )


async def run_agent(question: Question, service: ResearchService) -> Answer:
    started = time.monotonic()
    run_id = await service.create(question.question)
    async for _ in service.plan(run_id, question.question):
        pass
    planned = [item.text for item in (await service.state(run_id))["sub_questions"]]
    async for _ in service.approve(run_id, planned):
        pass
    seconds = time.monotonic() - started
    state = await service.state(run_id)
    async with get_session_factory()() as session:
        saved = await session.get(ResearchRun, run_id)
    return Answer(
        question_id=question.id,
        system="agent",
        claims=state["claims"],
        first_check=state["first_check"],
        disagreements=len(state["disagreements"]),
        limits_hit=list(dict.fromkeys(state.get("limits_hit", []))),
        seconds=round(seconds, 1),
        tokens=saved.tokens,
        cost_usd=saved.estimated_cost_usd,
    )


async def main(ids: list[str], max_embeddings: int) -> None:
    settings = get_settings()
    chosen = [item for item in questions() if not ids or item.id in ids]
    async with (
        httpx.AsyncClient(timeout=60) as api,
        research_service(settings, NoCache(get_session_factory())) as service,
    ):
        for question in chosen:
            path = answer_path("baseline", question.id)
            if not path.exists():
                save(path, await run_baseline(question, settings, api))
            path = answer_path("agent", question.id)
            if path.exists():
                continue
            used = await embeddings_used_today()
            if used + settings.max_chunks_per_report > max_embeddings:
                print(f"Stopped: {used} embeddings used today. Run this again tomorrow.")
                return
            try:
                answer = await run_agent(question, service)
            except Exception as error:  # noqa: BLE001 one broken question must not stop the rest
                print(f"{question.id}: failed with {type(error).__name__}, will be tried again")
                continue
            save(path, answer)
            kept = sum(not claim.removed for claim in answer.claims)
            print(f"{question.id}: {kept} claims, {answer.seconds:.0f}s, ${answer.cost_usd}")
    print("All chosen questions are done.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("ids", nargs="*")
    parser.add_argument("--max-embeddings", type=int, default=800)
    arguments = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    run(main(arguments.ids, arguments.max_embeddings))
