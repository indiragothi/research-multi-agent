"""Work done at startup and once a day."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Chunk, ResearchRun, ResponseCache, RunStatus, Source
from app.database.store import CACHE_DAYS

logger = logging.getLogger(__name__)

WORKING = (RunStatus.PLANNING, RunStatus.RESEARCHING, RunStatus.WRITING, RunStatus.VERIFYING)
ENDED = (RunStatus.DONE, RunStatus.FAILED)


class MaintenanceRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def interrupted_runs(self) -> list[ResearchRun]:
        """Users' runs that were stopped by a server restart."""
        query = select(ResearchRun).where(
            ResearchRun.user_id.is_not(None), ResearchRun.status.in_(WORKING)
        )
        async with self._sessions() as session:
            return list(await session.scalars(query))

    async def clean_up(self, days: int) -> None:
        """Delete raw working data. Reports, quotes and source links stay."""
        now = datetime.now(UTC)
        ended = func.coalesce(ResearchRun.finished_at, ResearchRun.created_at)
        old = select(ResearchRun.id).where(
            ResearchRun.status.in_(ENDED), ended < now - timedelta(days=days)
        )
        async with self._sessions.begin() as session:
            chunks = await session.execute(delete(Chunk).where(Chunk.run_id.in_(old)))
            await session.execute(
                update(Source)
                .where(Source.run_id.in_(old), Source.text.is_not(None))
                .values(text=None)
            )
            await session.execute(
                delete(ResponseCache).where(
                    ResponseCache.created_at < now - timedelta(days=CACHE_DAYS)
                )
            )
            run_ids = [str(run_id) for run_id in await session.scalars(old)]
            await delete_saved_steps(session, run_ids)
        logger.info("cleanup removed %s chunks", chunks.rowcount)


async def delete_saved_steps(session: AsyncSession, run_ids: list[str]) -> None:
    """LangGraph's tables hold copies of quotes and page text too."""
    for table in ("checkpoint_writes", "checkpoint_blobs", "checkpoints"):
        query = text(f"DELETE FROM {table} WHERE thread_id = ANY(:ids)")
        await session.execute(query, {"ids": run_ids})
