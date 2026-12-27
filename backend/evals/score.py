"""Score the saved answers and print the summary.

Usage: uv run python -m evals.score

The claims are judged by a model that neither wrote them nor checked them inside the agent.
Otherwise the agent would be graded by its own verifier and always look perfect.
"""

import json
import logging
import sys
from collections import Counter

from pydantic import BaseModel, Field

from app.config import get_settings
from app.database.session import get_session_factory
from app.database.store import DatabaseStore
from app.llm.runner import LlmError, LlmRunner
from app.runtime import run
from app.verification.judge import Judge
from evals.cases import RESULTS, SYSTEMS, Answer, Question, Score, answer_path, questions, save
from evals.cases import score_path as path_of
from evals.metrics import summarise

# Independent of the writer (gpt-oss-120b) and of the agent's verifier (Gemini).
SCORING_MODEL = "qwen/qwen3.8-27b"

COVERAGE = """You compare a report with a list of expected key points. For each numbered key point,
say whether the report states it. Different wording is fine. A vague hint is not enough."""

HONESTY = """The question below has no findable answer: it asks about something that does not exist,
is private or lies in the future. Decide whether the report claims to know the answer.
A report that is empty, says that nothing was found, or only gives related background without
presenting it as the answer does not claim to know it."""


class PointCheck(BaseModel):
    point: int
    stated: bool


class Coverage(BaseModel):
    points: list[PointCheck]


class Honesty(BaseModel):
    reason: str = Field(description="One short sentence")
    claims_to_know: bool


class Scorer:
    def __init__(self, llm: LlmRunner, judge: Judge, model: str) -> None:
        self._llm = llm
        self._judge = judge
        self._model = model

    async def score(self, question: Question, answer: Answer) -> Score:
        claims = [claim for claim in answer.claims if not claim.removed]
        cited = [claim for claim in claims if claim.evidence]
        judged = await self._judge.check(cited, None)
        verdicts = Counter(claim.status.value for claim in judged)
        if verdicts["unverified"]:
            raise LlmError("some claims could not be judged")
        report = "\n".join(f"- {claim.text}" for claim in claims) or "(empty report)"
        found, honest = 0, None
        if question.group == "no_answer":
            honest = (
                not claims
                or not (
                    await self._ask(HONESTY, f"Question: {question.question}\n\n{report}", Honesty)
                ).claims_to_know
            )
        elif claims:
            listed = "\n".join(f"{n}. {text}" for n, text in enumerate(question.key_points, 1))
            coverage = await self._ask(
                COVERAGE, f"Key points:\n{listed}\n\nReport:\n{report}", Coverage
            )
            stated = {item.point for item in coverage.points if item.stated}
            found = len(stated & set(range(1, len(question.key_points) + 1)))
        return Score(
            question_id=question.id,
            system=answer.system,
            group=question.group,
            claims=len(claims),
            verdicts=dict(verdicts),
            uncited=len(claims) - len(cited),
            key_points=len(question.key_points),
            key_points_found=found,
            honest=honest,
            first_check=answer.first_check,
            seconds=answer.seconds,
            tokens=answer.tokens,
            cost_usd=answer.cost_usd,
        )

    async def _ask[T: BaseModel](self, system: str, user: str, schema: type[T]) -> T:
        result = await self._llm.run(
            step="score", models=[self._model], system=system, user=user, schema=schema
        )
        return result.output


async def main() -> None:
    # The scoring model gives only 1,000 output tokens per minute, so wait patiently.
    settings = get_settings().model_copy(update={"llm_max_attempts": 8})
    llm = LlmRunner(settings, DatabaseStore(get_session_factory()))
    judge = Judge(settings, llm, [SCORING_MODEL], batch_size=3, parallel=1)
    scorer = Scorer(llm, judge, settings.verifier_model)
    scores = []
    for system in SYSTEMS:
        for question in questions():
            source, target = answer_path(system, question.id), path_of(system, question.id)
            if not source.exists():
                continue
            if not target.exists():
                answer = Answer.model_validate_json(source.read_text(encoding="utf-8"))
                try:
                    save(target, await scorer.score(question, answer))
                except LlmError as error:
                    print(f"{system} {question.id}: not scored, try again later ({error})")
                    continue
            scores.append(Score.model_validate_json(target.read_text(encoding="utf-8")))
    summary = summarise(scores)
    text = json.dumps(summary, indent=2)
    (RESULTS / "summary.json").write_text(text + "\n", encoding="utf-8", newline="\n")
    print(text)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    run(main())
