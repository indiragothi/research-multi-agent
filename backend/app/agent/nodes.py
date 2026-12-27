"""The steps of the research graph."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain, zip_longest

from langgraph.config import get_stream_writer
from langgraph.types import Command, Send, interrupt

from app.agent import prompts
from app.agent.schemas import (
    Claim,
    Disagreements,
    Draft,
    Evidence,
    Extraction,
    Gap,
    Plan,
    ResearchTask,
    State,
    SubQuestion,
)
from app.config import Settings
from app.database.models import RunStatus
from app.database.runs import RunRepository
from app.llm.runner import LlmError, LlmRunner
from app.retrieval.embed import EmbeddingError
from app.retrieval.retriever import Passage, Retriever
from app.retrieval.search import Search, SearchResult
from app.verification.quote import context_of, find_quote
from app.verification.verifier import Verifier

logger = logging.getLogger(__name__)

TIME_LIMIT = "time limit"
CALL_LIMIT = "LLM call limit"
MIN_SOURCES = 2
# Fits the evidence into one Groq request together with the prompt and the answer.
MAX_EVIDENCE_CHARS = 11_000


@dataclass(frozen=True)
class Deps:
    settings: Settings
    runs: RunRepository
    llm: LlmRunner
    search: Search
    retriever: Retriever
    clock: Callable[[], float] = time.time


class Nodes:
    def __init__(self, deps: Deps) -> None:
        self.d = deps
        self.s = deps.settings
        self.verifier = Verifier(deps.settings, deps.llm, deps.runs)

    async def plan(self, state: State) -> State:
        tell("Planning sub-questions")
        result = await self.d.llm.run(
            step="plan",
            models=[self.s.planner_model, self.s.fallback_model],
            system=prompts.PLAN.format(
                least=self.s.min_sub_questions, most=self.s.max_sub_questions
            ),
            user=state["question"],
            schema=Plan,
            run_id=state["run_id"],
        )
        return {"sub_questions": result.output.sub_questions[: self.s.max_sub_questions]}

    async def wait_for_approval(self, state: State) -> State:
        planned = state["sub_questions"]
        await self.d.runs.save_sub_questions(state["run_id"], [item.text for item in planned])
        await self.d.runs.set_status(state["run_id"], RunStatus.AWAITING_APPROVAL)
        # The graph stops here and is saved. It continues with the user's final list.
        approved: list[str] = interrupt({"sub_questions": [item.text for item in planned]})
        queries = {item.text: item.search_query for item in planned}
        final = [SubQuestion(text=text, search_query=queries.get(text, text)) for text in approved]
        await self.d.runs.save_sub_questions(state["run_id"], approved)
        await self.d.runs.set_status(state["run_id"], RunStatus.RESEARCHING)
        return {"sub_questions": final, "round": 1, "started_at": self.d.clock()}

    def start_research(self, state: State) -> list[Send]:
        """One researcher for each sub-question, all at the same time."""
        items = state["sub_questions"]
        # A quarter of the embedding places is kept for the second round.
        places = self.s.max_chunks_per_report * 3 // 4 // len(items)
        return [
            Send("research", self._task(state, number, item.search_query, places))
            for number, item in enumerate(items, start=1)
        ]

    def _task(self, state: State, number: int, query: str, places: int) -> ResearchTask:
        return ResearchTask(
            run_id=state["run_id"],
            number=number,
            sub_question=state["sub_questions"][number - 1].text,
            query=query,
            round=state["round"],
            started_at=state["started_at"],
            max_chunks=places,
        )

    async def research(self, task: ResearchTask) -> State:
        number = task["number"]
        tell(f"Researching sub-question {number}, round {task['round']}")
        # Leave time for writing and checking the report.
        seconds = self._seconds_left(task["started_at"]) - self.s.seconds_reserved_for_writing
        try:
            async with asyncio.timeout(max(seconds, 1)):
                evidence, gap = await self._research(task)
        except TimeoutError:
            return {"gaps": {number: Gap(enough=False)}, "limits_hit": [TIME_LIMIT]}
        except (LlmError, EmbeddingError) as error:
            # One failed researcher must not lose the work of the others.
            logger.warning("researcher %s failed: %s", number, error)
            return {
                "gaps": {number: Gap(enough=False)},
                "limits_hit": [f"research failed for sub-question {number}"],
            }
        tell(f"Found {len(evidence)} quotes for sub-question {number}")
        return {"evidence": evidence, "gaps": {number: gap}}

    async def _research(self, task: ResearchTask) -> tuple[list[Evidence], Gap]:
        limit = self.s.max_sources_per_sub_question
        # In the second round the first results are already known, so look further down.
        found = await self.d.search.all(task["query"], limit if task["round"] > 1 else 2)
        await self.d.retriever.collect(
            task["run_id"], task["sub_question"], mix_providers(found), task["max_chunks"], limit
        )
        passages = await self.d.retriever.search(task["run_id"], task["sub_question"])
        if not passages:
            return [], Gap(enough=False)
        listed = "\n\n".join(
            f"[{number}] {passage.title}\n{passage.text}"
            for number, passage in enumerate(passages, start=1)
        )
        result = await self.d.llm.run(
            step="extract",
            models=[self.s.extractor_model, self.s.fallback_model],
            system=prompts.EXTRACT.format(most=self.s.max_quotes_per_search),
            user=f"Sub-question: {task['sub_question']}\n\n{prompts.as_data(listed)}",
            schema=Extraction,
            run_id=task["run_id"],
        )
        evidence = real_quotes(result.output, passages, task["number"])
        enough = result.output.enough and bool(evidence)
        return evidence, Gap(enough=enough, missing_query=result.output.missing_query)

    async def check_gaps(self, state: State) -> Command:
        """Start a second round for weak sub-questions, if it is needed and still allowed."""
        weak = self._weak(state)
        if not weak or state["round"] >= self.s.max_search_rounds:
            return Command(goto="write")
        if self._seconds_left(state["started_at"]) < self.s.max_run_seconds / 2:
            return Command(goto="write", update={"limits_hit": [TIME_LIMIT]})
        used = await self.d.runs.llm_calls_used(state["run_id"])
        if used + len(weak) + self.s.calls_reserved_for_writing > self.s.max_llm_calls:
            return Command(goto="write", update={"limits_hit": [CALL_LIMIT]})
        places = self.s.max_chunks_per_report // 4 // len(weak)
        next_round = {**state, "round": state["round"] + 1}
        tasks = []
        for number in weak:
            query = state["gaps"][number].missing_query
            query = query or state["sub_questions"][number - 1].text
            tasks.append(Send("research", self._task(next_round, number, query, places)))
        return Command(goto=tasks, update={"round": next_round["round"]})

    async def write(self, state: State) -> State:
        await self.d.runs.set_status(state["run_id"], RunStatus.WRITING)
        evidence = select_evidence(state.get("evidence", []))
        if not evidence:
            return {"title": state["question"], "claims": []}
        tell("Writing the report")
        questions = "\n".join(
            f"{number}. {item.text}" for number, item in enumerate(state["sub_questions"], start=1)
        )
        result = await self.d.llm.run(
            step="write",
            models=[self.s.writer_model, self.s.fallback_model],
            system=prompts.WRITE,
            user=f"Main question: {state['question']}\n\nSub-questions:\n{questions}\n\n"
            f"{prompts.as_data(list_evidence(evidence))}",
            schema=Draft,
            run_id=state["run_id"],
        )
        return {"title": result.output.title, "claims": cited_claims(result.output, evidence)}

    async def verify(self, state: State) -> State:
        await self.d.runs.set_status(state["run_id"], RunStatus.VERIFYING)
        if not state["claims"]:
            return {"first_check": {}}
        tell(f"Checking {len(state['claims'])} claims against their sources")
        result = await self.verifier.verify(
            state["run_id"], state["claims"], self._seconds_left(state["started_at"])
        )
        removed = sum(claim.removed for claim in result.claims)
        tell(f"{len(result.claims) - removed} claims stay in the report")
        return {
            "claims": result.claims,
            "first_check": result.first_check,
            "limits_hit": result.limits_hit,
        }

    async def find_conflicts(self, state: State) -> State:
        evidence = select_evidence(state.get("evidence", []))
        if len({item.url for item in evidence}) < 2:
            return {"disagreements": []}
        if await self.d.runs.llm_calls_used(state["run_id"]) >= self.s.max_llm_calls:
            return {"disagreements": [], "limits_hit": [CALL_LIMIT]}
        tell("Looking for disagreements between sources")
        try:
            result = await self.d.llm.run(
                step="conflicts",
                models=[self.s.extractor_model, self.s.fallback_model],
                system=prompts.CONFLICTS,
                user=prompts.as_data(list_evidence(evidence)),
                schema=Disagreements,
                run_id=state["run_id"],
            )
        except LlmError as error:
            # The report is still useful without this section, but the reader must know.
            logger.warning("conflict check failed: %s", error)
            return {"disagreements": [], "limits_hit": ["disagreements were not checked"]}
        return {"disagreements": real_disagreements(result.output, evidence)}

    async def finish(self, state: State) -> State:
        limits = list(dict.fromkeys(state.get("limits_hit", [])))
        thin = self._thin(state)
        await self.d.runs.save_result(
            state["run_id"],
            state["claims"],
            report={"title": state["title"], "first_check": state["first_check"]},
            disagreements={"items": state["disagreements"]},
            thin_evidence={"sub_questions": thin},
            limits_hit={"items": limits},
            duration_seconds=round(self.d.clock() - state["started_at"], 1),
        )
        tell("Report ready")
        return {"thin_evidence": thin}

    def _weak(self, state: State) -> list[int]:
        """Numbers of the sub-questions that their researcher could not answer well."""
        gaps = state.get("gaps", {})
        numbers = range(1, len(state["sub_questions"]) + 1)
        return [number for number in numbers if number not in gaps or not gaps[number].enough]

    def _thin(self, state: State) -> list[int]:
        """Numbers of the sub-questions that are weak or rest on a single source."""
        sources: dict[int, set[str]] = {}
        for item in state.get("evidence", []):
            sources.setdefault(item.sub_question, set()).add(item.url)
        weak = self._weak(state)
        return [
            number
            for number in range(1, len(state["sub_questions"]) + 1)
            if number in weak or len(sources.get(number, ())) < MIN_SOURCES
        ]

    def _seconds_left(self, started_at: float) -> float:
        return self.s.max_run_seconds - (self.d.clock() - started_at)


def tell(message: str) -> None:
    """Send a progress message to whoever is watching the run."""
    get_stream_writer()({"message": message})


def mix_providers(results: list[SearchResult]) -> list[SearchResult]:
    """Take turns between web, arXiv and Wikipedia instead of using one after the other."""
    groups: dict[str, list[SearchResult]] = {}
    for result in results:
        groups.setdefault(result.type, []).append(result)
    return [item for item in chain(*zip_longest(*groups.values())) if item is not None]


def real_quotes(extraction: Extraction, passages: list[Passage], number: int) -> list[Evidence]:
    """Keep only quotes that exist word for word in the passage they name."""
    evidence = []
    for item in extraction.quotes:
        if not 1 <= item.passage <= len(passages):
            continue
        passage = passages[item.passage - 1]
        span = find_quote(passage.text, item.quote)
        if span is None:
            logger.info("dropped a quote that is not in its source")
            continue
        evidence.append(
            Evidence(
                sub_question=number,
                source_id=passage.source_id,
                url=passage.url,
                title=passage.title,
                quote=passage.text[span[0] : span[1]],
                context=context_of(passage.text, span),
                point=item.point,
            )
        )
    return evidence


def select_evidence(evidence: list[Evidence]) -> list[Evidence]:
    """Remove repeats and fit the size limit, taking turns between the sub-questions.

    The result depends only on the input, so evidence numbers mean the same in every step.
    """
    groups: dict[int, list[Evidence]] = {}
    seen = set()
    for item in evidence:
        key = (item.url, item.quote)
        if key not in seen:
            seen.add(key)
            groups.setdefault(item.sub_question, []).append(item)
    selected, size = [], 0
    for item in chain(*zip_longest(*(groups[number] for number in sorted(groups)))):
        if item is None:
            continue
        size += len(describe(0, item))
        if size > MAX_EVIDENCE_CHARS:
            break
        selected.append(item)
    return selected


def describe(number: int, item: Evidence) -> str:
    return (
        f"[{number}] sub-question {item.sub_question}, source: {item.title[:80]}\n"
        f'"{item.quote}"\nMeaning: {item.point}\n'
    )


def list_evidence(evidence: list[Evidence]) -> str:
    return "\n".join(describe(number, item) for number, item in enumerate(evidence, start=1))


def pick(evidence: list[Evidence], numbers: list[int]) -> list[Evidence]:
    return [evidence[n - 1] for n in dict.fromkeys(numbers) if 1 <= n <= len(evidence)]


def cited_claims(draft: Draft, evidence: list[Evidence]) -> list[Claim]:
    """Attach the evidence. A claim without any real evidence is dropped."""
    claims = [
        Claim(
            sub_question=item.sub_question, text=item.text, evidence=pick(evidence, item.evidence)
        )
        for item in draft.claims
    ]
    return sorted((claim for claim in claims if claim.evidence), key=lambda c: c.sub_question)


def real_disagreements(found: Disagreements, evidence: list[Evidence]) -> list[dict]:
    """Keep disagreements with at least two views that name different sources."""
    kept = []
    for item in found.items:
        views = [
            {
                "view": position.view,
                "sources": [
                    {"url": source.url, "title": source.title, "quote": source.quote}
                    for source in pick(evidence, position.evidence)
                ],
            }
            for position in item.positions
        ]
        views = [view for view in views if view["sources"]]
        if len(views) >= 2 and len({s["url"] for view in views for s in view["sources"]}) >= 2:
            kept.append({"topic": item.topic, "positions": views})
    return kept
