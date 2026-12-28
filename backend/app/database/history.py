"""Read, approve and delete runs. Every query names the user, so nobody sees another user's run."""

import uuid
from collections import defaultdict

from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.schemas import CitationOut, ClaimOut, RunDetail, RunSummary, SourceOut
from app.database.models import Citation, Claim, ResearchRun, RunStatus, Source, SubQuestion

SAMPLE = ResearchRun.is_sample & (ResearchRun.status == RunStatus.DONE)


class HistoryRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def runs(self, user_id: uuid.UUID) -> list[RunSummary]:
        return await self._list(ResearchRun.user_id == user_id)

    async def samples(self) -> list[RunSummary]:
        return await self._list(SAMPLE)

    async def run(self, run_id: uuid.UUID, user_id: uuid.UUID) -> RunDetail | None:
        return await self.detail(run_id, ResearchRun.user_id == user_id)

    async def sample(self, run_id: uuid.UUID) -> RunDetail | None:
        return await self.detail(run_id, SAMPLE)

    async def status(self, run_id: uuid.UUID, user_id: uuid.UUID) -> str | None:
        query = select(ResearchRun.status).where(*owned(run_id, user_id))
        async with self._sessions() as session:
            return await session.scalar(query)

    async def approve(self, run_id: uuid.UUID, user_id: uuid.UUID) -> bool:
        """True for one request only, also when two arrive together."""
        query = (
            update(ResearchRun)
            .where(*owned(run_id, user_id), ResearchRun.status == RunStatus.AWAITING_APPROVAL)
            .values(status=RunStatus.RESEARCHING)
            .returning(ResearchRun.id)
        )
        async with self._sessions.begin() as session:
            return await session.scalar(query) is not None

    async def delete(self, run_id: uuid.UUID, user_id: uuid.UUID) -> None:
        """Also deletes everything that belongs to the run, but not the usage event."""
        async with self._sessions.begin() as session:
            await session.execute(delete(ResearchRun).where(*owned(run_id, user_id)))

    async def _list(self, visible: ColumnElement[bool]) -> list[RunSummary]:
        query = select(ResearchRun).where(visible).order_by(ResearchRun.created_at.desc())
        async with self._sessions() as session:
            return [RunSummary.model_validate(run) for run in await session.scalars(query)]

    async def detail(self, run_id: uuid.UUID, visible: ColumnElement[bool]) -> RunDetail | None:
        async with self._sessions() as session:
            run = await session.scalar(select(ResearchRun).where(ResearchRun.id == run_id, visible))
            if run is None:
                return None
            questions = await session.scalars(
                select(SubQuestion)
                .where(SubQuestion.run_id == run_id)
                .order_by(SubQuestion.position)
            )
            questions = questions.all()
            claims = await session.scalars(
                select(Claim).where(Claim.run_id == run_id).order_by(Claim.position)
            )
            citations = defaultdict(list)
            for row in await session.scalars(
                select(Citation).join(Claim).where(Claim.run_id == run_id)
            ):
                citations[row.claim_id].append(CitationOut.model_validate(row))
            cited = {item.source_id for items in citations.values() for item in items}
            # Without the page text, which is large and not shown.
            sources = await session.execute(
                select(
                    Source.id, Source.url, Source.title, Source.type, Source.authors, Source.year
                ).where(Source.run_id == run_id, Source.id.in_(cited))
            )
            numbers = {item.id: item.position for item in questions}
            return RunDetail(
                **RunSummary.model_validate(run).model_dump(),
                title=(run.report or {}).get("title"),
                sub_questions=[item.text for item in questions],
                claims=[
                    ClaimOut(
                        sub_question=numbers.get(claim.sub_question_id, 0),
                        text=claim.text,
                        status=claim.status,
                        reason=claim.reason,
                        removed=claim.removed,
                        citations=citations[claim.id],
                    )
                    for claim in claims
                ],
                sources=[SourceOut.model_validate(row) for row in sources],
                disagreements=(run.disagreements or {}).get("items", []),
                thin_evidence=(run.thin_evidence or {}).get("sub_questions", []),
                limits_hit=(run.limits_hit or {}).get("items", []),
                duration_seconds=run.duration_seconds,
                tokens=run.tokens,
                estimated_cost_usd=run.estimated_cost_usd,
                error=run.error,
            )


def owned(run_id: uuid.UUID, user_id: uuid.UUID) -> tuple[ColumnElement[bool], ...]:
    return ResearchRun.id == run_id, ResearchRun.user_id == user_id
