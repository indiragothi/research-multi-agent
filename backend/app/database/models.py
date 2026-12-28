"""Database tables. Change them only together with an Alembic migration."""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any, ClassVar

from pgvector.sqlalchemy import Vector
from sqlalchemy import CheckConstraint, Computed, DateTime, ForeignKey, Index, MetaData, func, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

EMBEDDING_DIMENSIONS = 1024


class RunStatus(StrEnum):
    PLANNING = "planning"
    AWAITING_APPROVAL = "awaiting_approval"
    RESEARCHING = "researching"
    WRITING = "writing"
    VERIFYING = "verifying"
    DONE = "done"
    FAILED = "failed"


class ClaimStatus(StrEnum):
    SUPPORTED = "supported"
    PARTIAL = "partial"
    NOT_SUPPORTED = "not_supported"
    UNVERIFIED = "unverified"


def one_of(column: str, values: type[StrEnum]) -> str:
    return f"{column} IN ({', '.join(repr(value.value) for value in values)})"


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_name)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map: ClassVar = {datetime: DateTime(timezone=True), dict[str, Any]: JSONB}


class WithId:
    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, default=uuid.uuid4, server_default=text("gen_random_uuid()")
    )


class WithCreatedAt:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


def run_id_column() -> Mapped[uuid.UUID]:
    return mapped_column(ForeignKey("research_runs.id", ondelete="CASCADE"), index=True)


class Profile(WithCreatedAt, Base):
    """One app user. The migration links `id` to Supabase's auth.users table."""

    __tablename__ = "profiles"

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(unique=True)


class ResearchRun(WithId, WithCreatedAt, Base):
    __tablename__ = "research_runs"
    __table_args__ = (
        CheckConstraint(one_of("status", RunStatus), name="status"),
        Index("ix_research_runs_user_id_created_at", "user_id", "created_at"),
    )

    # Empty for runs started from scripts and evaluation.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    question: Mapped[str]
    status: Mapped[str] = mapped_column(default=RunStatus.PLANNING)
    is_sample: Mapped[bool] = mapped_column(default=False, server_default=text("false"))
    report: Mapped[dict[str, Any] | None]
    disagreements: Mapped[dict[str, Any] | None]
    thin_evidence: Mapped[dict[str, Any] | None]
    limits_hit: Mapped[dict[str, Any] | None]
    duration_seconds: Mapped[float | None]
    tokens: Mapped[int | None]
    estimated_cost_usd: Mapped[float | None]
    error: Mapped[str | None]
    finished_at: Mapped[datetime | None]


class SubQuestion(WithId, Base):
    __tablename__ = "sub_questions"

    run_id: Mapped[uuid.UUID] = run_id_column()
    text: Mapped[str]
    position: Mapped[int]


class Source(WithId, Base):
    __tablename__ = "sources"

    run_id: Mapped[uuid.UUID] = run_id_column()
    url: Mapped[str]
    title: Mapped[str]
    type: Mapped[str]
    # Known for research papers only.
    authors: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default=text("'[]'"))
    year: Mapped[int | None]
    fetched_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # Full page text. Set to null 7 days after the run finishes.
    text: Mapped[str | None]


class Chunk(WithId, Base):
    """A piece of a source. Deleted 7 days after the run finishes.

    A search always covers one run, which has at most 60 chunks, so an index on run_id
    and an exact comparison are enough. A vector index would add cost and lose accuracy.
    """

    __tablename__ = "chunks"

    run_id: Mapped[uuid.UUID] = run_id_column()
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    text: Mapped[str]
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR, Computed("to_tsvector('english'::regconfig, text)", persisted=True)
    )


class Claim(WithId, Base):
    __tablename__ = "claims"
    __table_args__ = (CheckConstraint(one_of("status", ClaimStatus), name="status"),)

    run_id: Mapped[uuid.UUID] = run_id_column()
    sub_question_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("sub_questions.id", ondelete="CASCADE")
    )
    text: Mapped[str]
    status: Mapped[str] = mapped_column(default=ClaimStatus.UNVERIFIED)
    reason: Mapped[str | None]
    position: Mapped[int]
    # Failed claims leave the report but stay here for the metrics.
    removed: Mapped[bool] = mapped_column(default=False, server_default=text("false"))


class Citation(WithId, Base):
    __tablename__ = "citations"

    claim_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("claims.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sources.id", ondelete="CASCADE"), index=True
    )
    quote: Mapped[str]
    context: Mapped[str]


class LlmCall(WithId, WithCreatedAt, Base):
    __tablename__ = "llm_calls"

    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("research_runs.id", ondelete="CASCADE"), index=True
    )
    step: Mapped[str]
    model: Mapped[str]
    tokens_in: Mapped[int]
    tokens_out: Mapped[int]
    latency_seconds: Mapped[float]


class UsageEvent(WithId, WithCreatedAt, Base):
    """One started report. It has no link to the run, so deleting a run does not free a slot."""

    __tablename__ = "usage_events"
    __table_args__ = (Index("ix_usage_events_user_id_created_at", "user_id", "created_at"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("profiles.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID]


class ResponseCache(WithCreatedAt, Base):
    __tablename__ = "response_cache"

    key: Mapped[str] = mapped_column(primary_key=True)
    value: Mapped[dict[str, Any]]
