"""Users and their limits.

Counting and adding happen in one transaction that holds a lock. Without the lock, two requests
at the same moment could both see one free place and both take it.
"""

import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Profile, ResearchRun, UsageEvent

# Any fixed numbers. Everyone who asks for the same number waits in line.
SIGNUP_LOCK = 7001
REPORT_LOCK = 7002


class LimitError(Exception):
    """The message is shown to the user."""


class UserRepository:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], settings: Settings) -> None:
        self._sessions = sessions
        self._s = settings

    async def exists(self, user_id: uuid.UUID) -> bool:
        async with self._sessions() as session:
            return await session.get(Profile, user_id) is not None

    async def sign_up(self, email: str, create: Callable[[], Awaitable[uuid.UUID]]) -> None:
        """`create` makes the account in Supabase. It runs only if a place is free."""
        async with self._sessions.begin() as session:
            await self._wait_for_free_place(session)
            session.add(Profile(id=await create(), email=email))

    async def join(self, user_id: uuid.UUID, email: str) -> None:
        """Give a place to an account that the owner made in the Supabase dashboard."""
        async with self._sessions.begin() as session:
            await lock(session, SIGNUP_LOCK)
            if await session.get(Profile, user_id) is None:
                await self._wait_for_free_place(session)
                session.add(Profile(id=user_id, email=email))

    async def _wait_for_free_place(self, session: AsyncSession) -> None:
        await lock(session, SIGNUP_LOCK)
        users = await session.scalar(select(func.count()).select_from(Profile))
        if users >= self._s.max_users:
            raise LimitError("All places are taken. New accounts are closed.")

    async def start_report(self, user_id: uuid.UUID, question: str) -> uuid.UUID:
        """Create the run and use one of today's reports."""
        run = ResearchRun(id=uuid.uuid4(), user_id=user_id, question=question)
        async with self._sessions.begin() as session:
            await lock(session, REPORT_LOCK)
            mine, everyone = await self._left_today(session, user_id)
            if mine <= 0:
                raise LimitError("You have used all your reports for today.")
            if everyone <= 0:
                raise LimitError(
                    "The app has reached its limit for today. Please come back tomorrow."
                )
            session.add(run)
            session.add(UsageEvent(user_id=user_id, run_id=run.id))
        return run.id

    async def reports_left(self, user_id: uuid.UUID) -> int:
        async with self._sessions() as session:
            return max(0, min(await self._left_today(session, user_id)))

    async def _left_today(self, session: AsyncSession, user_id: uuid.UUID) -> tuple[int, int]:
        now = datetime.now(ZoneInfo(self._s.day_timezone))
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        mine = func.count().filter(UsageEvent.user_id == user_id)
        query = select(mine, func.count()).where(UsageEvent.created_at >= midnight)
        used, used_by_all = (await session.execute(query)).one()
        return self._s.daily_reports_per_user - used, self._s.global_daily_reports - used_by_all

    async def give_back(self, run_id: uuid.UUID) -> None:
        """A failed report does not count."""
        async with self._sessions.begin() as session:
            await session.execute(delete(UsageEvent).where(UsageEvent.run_id == run_id))


async def lock(session: AsyncSession, number: int) -> None:
    """Wait for the lock. It is released when the transaction ends."""
    await session.execute(select(func.pg_advisory_xact_lock(number)))
