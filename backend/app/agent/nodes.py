"""The steps of the research graph."""

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from itertools import chain, islice, zip_longest

from langgraph.types import Command, Send, interrupt

from app.agent import prompts
from app.agent.progress import Stage, count, tell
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
from app.database.models import ClaimStatus, RunStatus
from app.database.runs import RunRepository
from app.llm.runner import LlmError, LlmRunner
from app.retrieval.embed import EmbeddingError
from app.retrieval.retriever import Passage, Retriever
from app.retrieval.search import Search, SearchResult
from app.verification.judge import Judge
from app.verification.quote import context_of, find_quote
from app.verification.verifier import Verifier

logger = logging.getLogger(__name__)

TIME_LIMIT = "time limit"
CALL_LIMIT = "LLM call limit"
MIN_SOURCES = 2
MAX_DISAGREEMENTS = 3
NOT_COMPARED = "disagreements were not checked"
# The topic of a disagreement and its views
type Views = tuple[str, list[Claim]]
# How the extractor sees the type of a source
KINDS = {"arxiv": "research paper", "wikipedia": "encyclopedia"}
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
        self.judge = Judge(deps.settings, deps.llm)

    async def plan(self, state: State) -> State:
        tell("plan", "Splitting your question into smaller ones")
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
        known = {item.text: item for item in planned}
        # A question from the user has no search words, so it is searched as it is.
        final = [
            known.get(text) or SubQuestion(text=text, search_query=text, paper_query=text)
            for text in approved
        ]
        await self.d.runs.save_sub_questions(state["run_id"], approved)
        await self.d.runs.set_status(state["run_id"], RunStatus.RESEARCHING)
        return {"sub_questions": final, "round": 1, "started_at": self.d.clock()}

    def start_research(self, state: State) -> list[Send]:
        """One researcher for each sub-question, all at the same time."""
        items = state["sub_questions"]
        # A quarter of the embedding places is kept for the second round.
        places = self.s.max_chunks_per_report * 3 // 4 // len(items)
        return [
            Send("research", self._task(state, number, item.search_query, item.paper_query, places))
            for number, item in enumerate(items, start=1)
        ]

    def _task(
        self, state: State, number: int, query: str, paper_query: str, places: int
    ) -> ResearchTask:
        return ResearchTask(
            run_id=state["run_id"],
            number=number,
            sub_question=state["sub_questions"][number - 1].text,
            query=query,
            paper_query=paper_query,
            round=state["round"],
            started_at=state["started_at"],
            max_chunks=places,
        )

    async def research(self, task: ResearchTask) -> State:
        number = task["number"]
        # Leave time for writing and checking the report.
        seconds = self._seconds_left(task["started_at"]) - self.s.seconds_reserved_for_writing
        try:
            async with asyncio.timeout(max(seconds, 1)):
                evidence, gap = await self._research(task)
        except TimeoutError:
            tell("research", "Stopped, the time is over", question=number, done=True)
            return {"gaps": {number: Gap(enough=False)}, "limits_hit": [TIME_LIMIT]}
        except (LlmError, EmbeddingError) as error:
            # One failed researcher must not lose the work of the others.
            logger.warning("researcher %s failed: %s", number, error)
            tell("research", "This part did not work", question=number, done=True)
            return {
                "gaps": {number: Gap(enough=False)},
                "limits_hit": [f"research failed for sub-question {number}"],
            }
        found = count(len(evidence), "quote")
        message = f"Found {found}" if task["round"] == 1 else f"Found {found} in a second search"
        tell("research", message, question=number, done=True, quotes=len(evidence))
        return {"evidence": evidence, "gaps": {number: gap}}

    async def _research(self, task: ResearchTask) -> tuple[list[Evidence], Gap]:
        def say(stage: Stage, message: str) -> None:
            tell("research", message, question=task["number"], stage=stage)

        limit = self.s.max_sources_per_sub_question
        say("search", "Searching the web, research papers and Wikipedia")
        # In the second round the first results are already known, so look further down.
        found = await self.d.search.all(
            task["query"], task["paper_query"], limit if task["round"] > 1 else 2
        )
        await self.d.retriever.collect(
            task["run_id"],
            task["sub_question"],
            mix_providers(found),
            task["max_chunks"],
            limit,
            say,
        )
        say("quote", "Finding the passages that answer the question")
        passages = await self.d.retriever.search(task["run_id"], task["sub_question"])
        if not passages:
            return [], Gap(enough=False)
        say("quote", f"Copying exact quotes from {count(len(passages), 'passage')}")
        listed = "\n\n".join(
            f"[{number}] {KINDS.get(passage.type, 'website')}: {passage.title}\n{passage.text}"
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
            tasks.append(Send("research", self._task(next_round, number, query, query, places)))
        return Command(goto=tasks, update={"round": next_round["round"]})

    async def write(self, state: State) -> State:
        await self.d.runs.set_status(state["run_id"], RunStatus.WRITING)
        evidence = select_evidence(state.get("evidence", []))
        if not evidence:
            tell("write", "No source answered the question, so there is nothing to claim")
            return {"title": state["question"], "claims": []}
        tell("write", f"Writing claims from {count(len(evidence), 'quote')}")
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
        tell("check", f"Comparing {count(len(state['claims']), 'claim')} with their sources")
        result = await self.verifier.verify(
            state["run_id"],
            state["claims"],
            self._seconds_left(state["started_at"]),
            lambda message: tell("check", message),
        )
        kept = sum(not claim.removed for claim in result.claims)
        tell("check", f"{count(kept, 'claim')} can stay in the report")
        return {
            "claims": result.claims,
            "first_check": result.first_check,
            "limits_hit": result.limits_hit,
        }

    async def find_conflicts(self, state: State) -> State:
        evidence = select_evidence(state.get("evidence", []))
        if len({item.url for item in evidence}) < 2:
            return {"disagreements": []}
        # One call finds the disagreements and two check them.
        if await self.d.runs.llm_calls_used(state["run_id"]) + 3 > self.s.max_llm_calls:
            return {"disagreements": [], "limits_hit": [CALL_LIMIT]}
        tell("check", "Looking for places where sources disagree")
        try:
            result = await self.d.llm.run(
                step="conflicts",
                models=[self.s.extractor_model, self.s.fallback_model],
                system=prompts.CONFLICTS.format(most=MAX_DISAGREEMENTS),
                user=f"Question: {state['question']}\n\n{prompts.as_data(list_evidence(evidence))}",
                schema=Disagreements,
                run_id=state["run_id"],
            )
        except LlmError as error:
            # The report is still useful without this section, but the reader must know.
            logger.warning("conflict check failed: %s", error)
            return {"disagreements": [], "limits_hit": [NOT_COMPARED]}
        found = real_disagreements(result.output, evidence)
        # The model that found them must not be the one that confirms them. Each view is checked
        # against its quotes like a claim, and the views of one topic against each other.
        checked, opposite = await asyncio.gather(
            self.judge.check([view for _, views in found for view in views], state["run_id"]),
            self.judge.disagree(found, state["run_id"]),
        )
        if opposite is None or any(view.status == ClaimStatus.UNVERIFIED for view in checked):
            return {"disagreements": [], "limits_hit": [NOT_COMPARED]}
        rest = iter(checked)
        kept = []
        for number, (topic, views) in enumerate(found, start=1):
            supported = [
                view for view in islice(rest, len(views)) if view.status == ClaimStatus.SUPPORTED
            ]
            # All views were compared together, so a refused view ends the disagreement.
            if number in opposite and len(supported) == len(views):
                kept.append(as_saved(topic, views))
        return {"disagreements": kept}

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
        tell("report", "Your report is ready")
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


def mix_providers(results: list[SearchResult]) -> list[SearchResult]:
    """Take turns between papers, web and Wikipedia. Papers come first, as the best evidence."""
    groups: dict[str, list[SearchResult]] = {"arxiv": [], "web": [], "wikipedia": []}
    for result in results:
        groups[result.type].append(result)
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


def real_disagreements(found: Disagreements, evidence: list[Evidence]) -> list[Views]:
    """Each kept disagreement as its topic and one claim for each view, ready for the verifier."""
    kept = []
    for item in found.items:
        views = [
            Claim(sub_question=0, text=position.view, evidence=pick(evidence, position.evidence))
            for position in item.positions
        ]
        if are_opposed(views):
            kept.append((item.topic, [view for view in views if view.evidence]))
    return kept[:MAX_DISAGREEMENTS]


def are_opposed(views: list[Claim]) -> bool:
    """At least two views with quotes, from more than one source."""
    views = [view for view in views if view.evidence]
    return len(views) >= 2 and len({item.url for view in views for item in view.evidence}) >= 2


def as_saved(topic: str, views: list[Claim]) -> dict:
    return {
        "topic": topic,
        "positions": [
            {
                "view": view.text,
                "sources": [
                    {"url": item.url, "title": item.title, "quote": item.quote}
                    for item in view.evidence
                ],
            }
            for view in views
        ],
    }
