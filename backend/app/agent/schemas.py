"""Data passed between the agent's steps, and the shapes the LLMs must return."""

import operator
import uuid
from typing import Annotated, TypedDict

from pydantic import BaseModel, Field, field_validator

from app.database.models import ClaimStatus


# What the LLMs return
class SubQuestion(BaseModel):
    text: str = Field(description="A clear question")
    search_query: str = Field(description="2 to 5 important keywords for a search engine")
    paper_query: str = Field(
        description="2 to 4 technical terms that the title or abstract of a research paper on "
        "this would contain"
    )


class Plan(BaseModel):
    sub_questions: list[SubQuestion]

    @field_validator("sub_questions")
    @classmethod
    def not_only_one(cls, value: list[SubQuestion]) -> list[SubQuestion]:
        """Small models sometimes stop after one. An invalid answer makes the runner ask again."""
        if len(value) < 2:
            raise ValueError("a plan needs at least two sub-questions")
        return value


class ExtractedQuote(BaseModel):
    passage: int = Field(description="Number of the passage")
    quote: str = Field(description="Exact words copied from the passage, at most 300 characters")
    point: str = Field(description="What the quote tells us, in one sentence")


class Extraction(BaseModel):
    quotes: list[ExtractedQuote]
    enough: bool = Field(description="True if the quotes answer the sub-question")
    missing_query: str = Field(
        description="If not enough: 2 to 5 search keywords for what is missing. Otherwise empty."
    )


class DraftClaim(BaseModel):
    sub_question: int = Field(description="0 for the short overall answer, else its number")
    text: str = Field(description="One factual statement")
    evidence: list[int] = Field(description="Numbers of the evidence that supports it")


class Draft(BaseModel):
    title: str
    claims: list[DraftClaim]


class Position(BaseModel):
    view: str
    evidence: list[int]


class Disagreement(BaseModel):
    topic: str
    positions: list[Position]


class Disagreements(BaseModel):
    items: list[Disagreement]


# What the graph keeps in its state
class Evidence(BaseModel):
    sub_question: int
    source_id: uuid.UUID
    url: str
    title: str
    quote: str
    context: str
    point: str


class Gap(BaseModel):
    enough: bool
    missing_query: str = ""


class Claim(BaseModel):
    sub_question: int
    text: str
    evidence: list[Evidence]
    status: ClaimStatus = ClaimStatus.UNVERIFIED
    reason: str | None = None
    removed: bool = False


class State(TypedDict, total=False):
    run_id: uuid.UUID
    question: str
    sub_questions: list[SubQuestion]
    started_at: float
    round: int
    # Researchers run in parallel, so their results are joined and not overwritten.
    evidence: Annotated[list[Evidence], operator.add]
    gaps: Annotated[dict[int, Gap], operator.or_]
    limits_hit: Annotated[list[str], operator.add]
    title: str
    claims: list[Claim]
    first_check: dict[str, int]
    disagreements: list[dict]
    thin_evidence: list[int]


class ResearchTask(TypedDict):
    """The input of one researcher."""

    run_id: uuid.UUID
    number: int
    sub_question: str
    query: str
    paper_query: str
    round: int
    started_at: float
    max_chunks: int
