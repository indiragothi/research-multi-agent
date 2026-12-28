"""What the API receives and returns."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=10, max_length=500)]
SubQuestionText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=5, max_length=300)
]


class Signup(BaseModel):
    email: str = Field(max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    # Supabase uses bcrypt, which ignores everything after 72 bytes.
    password: str = Field(min_length=8, max_length=72)

    @field_validator("email")
    @classmethod
    def lower_case(cls, value: str) -> str:
        return value.lower()


class NewRun(BaseModel):
    question: Question


class Approval(BaseModel):
    sub_questions: list[SubQuestionText] = Field(min_length=1, max_length=5)


class Me(BaseModel):
    email: str
    reports_left_today: int
    daily_limit: int


class FromRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RunSummary(FromRow):
    id: uuid.UUID
    question: str
    status: str
    created_at: datetime
    finished_at: datetime | None


class CitationOut(FromRow):
    source_id: uuid.UUID
    quote: str
    context: str


class ClaimOut(BaseModel):
    # 0 is the short overall answer.
    sub_question: int
    text: str
    status: str
    reason: str | None
    removed: bool
    citations: list[CitationOut]


class SourceOut(FromRow):
    id: uuid.UUID
    url: str
    title: str
    type: str
    # Known for research papers only.
    authors: list[str]
    year: int | None


class RunDetail(RunSummary):
    title: str | None
    sub_questions: list[str]
    claims: list[ClaimOut]
    sources: list[SourceOut]
    disagreements: list[dict[str, Any]]
    # Numbers of sub-questions that rest on little evidence.
    thin_evidence: list[int]
    limits_hit: list[str]
    duration_seconds: float | None
    tokens: int | None
    estimated_cost_usd: float | None
    error: str | None
