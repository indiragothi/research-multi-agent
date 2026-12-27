"""Questions, saved answers and where they are kept."""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.agent.schemas import Claim

FOLDER = Path(__file__).parent
QUESTIONS = FOLDER / "data" / "questions.jsonl"
ATTACKS = FOLDER / "data" / "attacks.jsonl"
RESULTS = FOLDER / "results"
SYSTEMS = ("baseline", "agent")


class Question(BaseModel):
    id: str
    group: str
    question: str
    key_points: list[str]


class Answer(BaseModel):
    """What one system answered to one question."""

    question_id: str
    system: str
    claims: list[Claim]
    # Agent only: verdicts before correction, by the agent's own verifier.
    first_check: dict[str, int] = {}
    disagreements: int = 0
    limits_hit: list[str] = []
    seconds: float
    tokens: int
    cost_usd: float | None


class Score(BaseModel):
    question_id: str
    system: str
    group: str
    claims: int
    verdicts: dict[str, int]
    # Claims without a real quote from a real source.
    uncited: int
    key_points: int = 0
    key_points_found: int = 0
    # Only for questions that have no good answer.
    honest: bool | None = None
    first_check: dict[str, int] = {}
    seconds: float
    tokens: int
    cost_usd: float | None


def read_lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def questions() -> list[Question]:
    return [Question.model_validate(line) for line in read_lines(QUESTIONS)]


def answer_path(system: str, question_id: str) -> Path:
    return RESULTS / "answers" / system / f"{question_id}.json"


def score_path(system: str, question_id: str) -> Path:
    return RESULTS / "scores" / system / f"{question_id}.json"


def save(path: Path, item: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(item.model_dump_json(indent=1) + "\n", encoding="utf-8", newline="\n")
