import uuid

import pytest
from langgraph.checkpoint.memory import InMemorySaver

from app.agent.checkpoints import serializer
from app.agent.nodes import CALL_LIMIT, Deps, mix_providers, select_evidence
from app.agent.schemas import Evidence, Plan
from app.agent.service import ResearchService
from app.config import Settings
from app.database.models import RunStatus
from app.llm.runner import LlmError, LlmResult
from app.retrieval.retriever import Passage
from app.retrieval.search import SearchResult

pytestmark = pytest.mark.anyio

FACT = "RAG reduced wrong answers by half in one test."
PLAN = {
    "sub_questions": [
        {"text": f"Question {i}?", "search_query": f"q{i}", "paper_query": f"p{i}"}
        for i in (1, 2, 3)
    ]
}
GOOD = {
    "quotes": [{"passage": 1, "quote": FACT, "point": "RAG helps"}],
    "enough": True,
    "missing_query": "",
}
INVENTED = {
    "quotes": [{"passage": 1, "quote": "RAG removes every error forever.", "point": "x"}],
    "enough": True,
    "missing_query": "better words",
}
DRAFT = {
    "title": "Report",
    "claims": [
        {"sub_question": 1, "text": "RAG halved wrong answers in one test.", "evidence": [1]},
        {"sub_question": 2, "text": "This cites evidence that does not exist.", "evidence": [99]},
    ],
}


class World:
    """Fakes for everything outside the graph. Counts what the graph does."""

    def __init__(self, extractions: dict[str, list] | None = None, calls_used: int = 0) -> None:
        self.extractions = extractions or {}
        self.calls_used = calls_used
        self.statuses: list[str] = []
        self.queries: list[str] = []
        self.paper_queries: list[str] = []
        self.steps: list[str] = []
        self.places = 0
        self.result = None
        self.page = f"Intro. {FACT} More."
        self.verdicts: list = []
        self.conflicts: dict = {"items": []}
        self.relation: str | Exception = "opposite"
        self.rewrite = "In one test, RAG halved wrong answers."

    # runs
    async def create(self, question, user_id=None):
        return uuid.uuid4()

    async def set_status(self, run_id, status, **values):
        self.statuses.append(status)

    async def llm_calls_used(self, run_id):
        return self.calls_used

    async def source_texts(self, source_ids):
        return dict.fromkeys(source_ids, self.page)

    async def save_sub_questions(self, run_id, texts):
        self.approved = texts

    async def save_result(self, run_id, claims, **values):
        self.result = {"claims": claims, **values}

    # search and retriever
    async def all(self, query, paper_query, limit):
        self.queries.append(query)
        self.paper_queries.append(paper_query)
        return []

    async def collect(self, run_id, question, results, max_chunks, max_sources, say):
        self.places += max_chunks
        say("embed", "Embedding")

    async def search(self, run_id, question):
        # One source for each question, all with the same fact in them.
        url = f"https://example.com/{question}"
        return [Passage(uuid.uuid4(), uuid.uuid4(), "Title", url, f"Intro. {FACT} More.")]

    # LLM
    async def run(self, *, step, models, system, user, schema, run_id):
        self.steps.append(step)
        if step == "extract":
            question = user.split("\n")[0].removeprefix("Sub-question: ")
            answers = self.extractions.get(question)
            answer = answers.pop(0) if answers else GOOD
        elif step == "verify":
            self.checked_by = models
            answer = self.verdicts.pop(0) if self.verdicts else "supported"
            if isinstance(answer, str):
                answer = {"verdicts": [{"claim": 1, "reason": "why", "status": answer}]}
        elif step == "compare":
            assert models == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite"]
            answer = self.relation
            if isinstance(answer, str):
                answer = {"comparisons": [{"topic": 1, "reason": "why", "relation": answer}]}
        elif step == "rewrite":
            answer = {"rewrites": [{"claim": 1, "text": self.rewrite}]}
        else:
            answer = {"plan": PLAN, "write": DRAFT, "conflicts": self.conflicts}[step]
        if isinstance(answer, Exception):
            raise answer
        return LlmResult(schema.model_validate(answer), models[0], cached=False)

    def service(self, checkpointer) -> ResearchService:
        search = type("FakeSearch", (), {"all": self.all})()
        deps = Deps(Settings(_env_file=None), self, self, search, self)
        return ResearchService(deps, checkpointer)


@pytest.fixture
def saver() -> InMemorySaver:
    return InMemorySaver(serde=serializer())


async def drain(stream) -> list[dict]:
    return [message async for message in stream]


async def research(world: World, saver, approved: list[str]) -> uuid.UUID:
    service = world.service(saver)
    run_id = await service.create("Main?")
    await drain(service.plan(run_id, "Main?"))
    await drain(service.approve(run_id, approved))
    return run_id


ALL = ["Question 1?", "Question 2?", "Question 3?"]


async def test_waits_for_approval_and_continues_after_a_restart(saver) -> None:
    world = World()
    service = world.service(saver)
    run_id = await service.create("Main?")
    await drain(service.plan(run_id, "Main?"))
    assert world.steps == ["plan"]
    assert world.statuses == [RunStatus.AWAITING_APPROVAL]

    # A new service with the same saved state stands in for a restarted server.
    await drain(world.service(saver).approve(run_id, ["Question 1?", "My own question?"]))
    assert world.approved == ["Question 1?", "My own question?"]
    # The planned question keeps its search words, the user's question is searched as it is.
    assert sorted(world.queries) == ["My own question?", "q1"]
    assert sorted(world.paper_queries) == ["My own question?", "p1"]
    assert world.result is not None


async def test_claims_without_real_evidence_are_dropped(saver) -> None:
    world = World()
    await research(world, saver, ALL)
    [claim] = world.result["claims"]
    assert claim.evidence[0].quote == FACT
    assert claim.status == "supported"


async def test_invented_quote_is_dropped_and_starts_a_second_round(saver) -> None:
    world = World({"Question 2?": [INVENTED, GOOD]})
    await research(world, saver, ALL)
    assert world.queries[3:] == ["better words"]
    assert world.steps.count("extract") == 4
    assert world.places <= 60


async def test_no_second_round_without_calls_left(saver) -> None:
    world = World({"Question 2?": [INVENTED]}, calls_used=11)
    await research(world, saver, ALL)
    assert world.steps.count("extract") == 3
    assert world.result["limits_hit"] == {"items": [CALL_LIMIT]}
    assert 2 in world.result["thin_evidence"]["sub_questions"]


async def test_one_failed_researcher_does_not_stop_the_run(saver) -> None:
    world = World({"Question 3?": [LlmError("down"), LlmError("down")]})
    await research(world, saver, ALL)
    assert len(world.result["claims"]) == 1
    assert 3 in world.result["thin_evidence"]["sub_questions"]


async def test_no_evidence_gives_an_empty_report_not_an_invented_one(saver) -> None:
    empty = {"quotes": [], "enough": False, "missing_query": ""}
    world = World({question: [empty, empty] for question in ALL})
    await research(world, saver, ALL)
    assert world.result["claims"] == []
    assert "write" not in world.steps


async def test_failure_is_saved(saver) -> None:
    world = World()

    async def broken(**_):
        raise LlmError("secret details")

    world.run = broken
    service = world.service(saver)
    with pytest.raises(LlmError):
        await drain(service.plan(uuid.uuid4(), "Main?"))
    assert world.statuses == [RunStatus.FAILED]


def test_evidence_selection_takes_turns_and_fits_the_limit() -> None:
    def item(sub_question: int, name: str) -> Evidence:
        quote = f"{name} " + "x" * 1000
        return Evidence(
            sub_question=sub_question,
            source_id=uuid.uuid4(),
            url="u",
            title="t",
            quote=quote,
            context="",
            point="",
        )

    evidence = [item(1, f"a{i}") for i in range(20)] + [item(2, "b0"), item(2, "b0")]
    selected = select_evidence(evidence)
    assert [chosen.sub_question for chosen in selected[:3]] == [1, 2, 1]
    assert len(selected) == 10


def test_providers_take_turns() -> None:
    def result(name: str, kind: str) -> SearchResult:
        return SearchResult(title=name, url=name, snippet="", type=kind)

    results = [result("w1", "web"), result("w2", "web"), result("a1", "arxiv")]
    assert [item.title for item in mix_providers(results)] == ["a1", "w1", "w2"]


async def test_progress_names_every_step_and_question(saver) -> None:
    world = World()
    world.verdicts = ["partial", "supported"]
    service = world.service(saver)
    run_id = await service.create("Main?")
    news = await drain(service.plan(run_id, "Main?"))
    news += await drain(service.approve(run_id, ALL))
    assert list(dict.fromkeys(item["step"] for item in news)) == [
        "plan",
        "research",
        "write",
        "check",
        "report",
    ]
    second = [item for item in news if item.get("question") == 2]
    stages = dict.fromkeys(item["stage"] for item in second if "stage" in item)
    assert list(stages) == ["search", "embed", "quote"]
    assert (second[-1]["done"], second[-1]["quotes"]) == (True, 1)
    assert any("rewriting it" in item["message"] for item in news)


def test_a_plan_with_one_question_is_invalid() -> None:
    with pytest.raises(ValueError, match="at least two"):
        Plan.model_validate({"sub_questions": PLAN["sub_questions"][:1]})


def opposed(first: list[int], second: list[int]) -> dict:
    views = [{"view": "Faster.", "evidence": first}, {"view": "Slower.", "evidence": second}]
    item = {"topic": "Speed", "positions": views}
    return {"items": [item]}


def verdicts(*statuses: str) -> dict:
    return {
        "verdicts": [
            {"claim": number, "reason": "why", "status": status}
            for number, status in enumerate(statuses, start=1)
        ]
    }


async def test_a_disagreement_is_kept_when_the_checker_agrees_with_both_views(saver) -> None:
    world = World()
    world.conflicts = opposed([1], [2])
    world.verdicts = ["supported", verdicts("supported", "supported")]
    await research(world, saver, ALL)
    [item] = world.result["disagreements"]["items"]
    assert [position["view"] for position in item["positions"]] == ["Faster.", "Slower."]
    assert item["positions"][0]["sources"][0]["quote"] == FACT


@pytest.mark.parametrize(
    ("found", "answer"),
    [
        (opposed([1], [2]), verdicts("supported", "partial")),  # a view says too much
        (opposed([1], [1]), None),  # only one source
        (opposed([1], [99]), None),  # a view without a quote
    ],
)
async def test_weak_disagreements_are_dropped(saver, found, answer) -> None:
    world = World()
    world.conflicts = found
    world.verdicts = ["supported", *([answer] if answer else [])]
    await research(world, saver, ALL)
    assert world.result["disagreements"]["items"] == []
    # The checker is asked only if there is something to check.
    assert world.steps.count("verify") == (2 if answer else 1)


async def test_views_that_can_both_be_true_are_dropped(saver) -> None:
    world = World()
    world.conflicts = opposed([1], [2])
    world.verdicts = ["supported", verdicts("supported", "supported")]
    world.relation = "compatible"
    await research(world, saver, ALL)
    assert world.result["disagreements"]["items"] == []
    assert world.result["limits_hit"]["items"] == []


@pytest.mark.parametrize("broken", ["quotes", "comparison"])
async def test_the_reader_is_told_if_disagreements_could_not_be_checked(saver, broken) -> None:
    world = World()
    world.conflicts = opposed([1], [2])
    world.verdicts = ["supported", verdicts("supported", "supported")]
    if broken == "quotes":
        world.verdicts[1] = LlmError("down")
    else:
        world.relation = LlmError("down")
    await research(world, saver, ALL)
    assert world.result["disagreements"]["items"] == []
    assert "disagreements were not checked" in world.result["limits_hit"]["items"]
