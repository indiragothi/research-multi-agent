"""Save the progress and the result of a research run."""

import uuid
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.schemas import Claim as ReportClaim
from app.config import get_settings
from app.database.models import (
    Chunk,
    Citation,
    Claim,
    LlmCall,
    ResearchRun,
    RunStatus,
    Source,
    SubQuestion,
)
from app.llm.prices import cost_usd, total_cost


class RunRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def create(self, question: str, user_id: uuid.UUID | None = None) -> uuid.UUID:
        run = ResearchRun(id=uuid.uuid4(), question=question, user_id=user_id)
        async with self._sessions.begin() as session:
            session.add(run)
        return run.id

    async def set_status(self, run_id: uuid.UUID, status: RunStatus, **values: Any) -> None:
        query = update(ResearchRun).where(ResearchRun.id == run_id)
        async with self._sessions.begin() as session:
            await session.execute(query.values(status=status, **values))

    async def llm_calls_used(self, run_id: uuid.UUID) -> int:
        query = select(func.count()).select_from(LlmCall).where(LlmCall.run_id == run_id)
        async with self._sessions() as session:
            return await session.scalar(query)

    async def source_texts(self, source_ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
        query = select(Source.id, Source.text).where(Source.id.in_(source_ids))
        async with self._sessions() as session:
            return {row.id: row.text or "" for row in await session.execute(query)}

    async def save_sub_questions(self, run_id: uuid.UUID, texts: list[str]) -> None:
        async with self._sessions.begin() as session:
            await session.execute(delete(SubQuestion).where(SubQuestion.run_id == run_id))
            session.add_all(
                SubQuestion(run_id=run_id, text=text, position=position)
                for position, text in enumerate(texts, start=1)
            )

    async def save_result(
        self, run_id: uuid.UUID, claims: list[ReportClaim], **values: Any
    ) -> None:
        """Save the claims and close the run. Safe to repeat if a run is resumed."""
        async with self._sessions.begin() as session:
            await session.execute(delete(Claim).where(Claim.run_id == run_id))
            rows = await session.execute(
                select(SubQuestion.position, SubQuestion.id).where(SubQuestion.run_id == run_id)
            )
            sub_question_ids = dict(rows.all())
            saved = [
                Claim(
                    id=uuid.uuid4(),
                    run_id=run_id,
                    sub_question_id=sub_question_ids.get(claim.sub_question),
                    text=claim.text,
                    status=claim.status,
                    reason=claim.reason,
                    position=position,
                    removed=claim.removed,
                )
                for position, claim in enumerate(claims, start=1)
            ]
            session.add_all(saved)
            await session.flush()
            session.add_all(
                Citation(
                    claim_id=row.id,
                    source_id=item.source_id,
                    quote=item.quote,
                    context=item.context,
                )
                for row, claim in zip(saved, claims, strict=True)
                for item in claim.evidence
            )
            tokens, cost = await usage(session, run_id)
            await session.execute(
                update(ResearchRun)
                .where(ResearchRun.id == run_id)
                .values(
                    status=RunStatus.DONE,
                    tokens=tokens,
                    estimated_cost_usd=cost,
                    finished_at=func.now(),
                    **values,
                )
            )


async def usage(session: AsyncSession, run_id: uuid.UUID) -> tuple[int, float | None]:
    """LLM tokens, and the price of the LLM calls and embeddings at paid rates."""
    calls = await session.execute(
        select(LlmCall.model, func.sum(LlmCall.tokens_in), func.sum(LlmCall.tokens_out))
        .where(LlmCall.run_id == run_id)
        .group_by(LlmCall.model)
    )
    models = calls.all()
    chars = await session.scalar(
        select(func.coalesce(func.sum(func.length(Chunk.text)), 0)).where(Chunk.run_id == run_id)
    )
    # The embedding API reports no token count. English text has about 4 characters per token.
    costs = [cost_usd(get_settings().embedding_model, chars / 4)]
    costs += [cost_usd(*row) for row in models]
    return sum(row[1] + row[2] for row in models), total_cost(costs)
