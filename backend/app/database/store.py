"""Response cache and LLM call log."""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import LlmCall, ResponseCache

CACHE_DAYS = 7


@dataclass(frozen=True)
class CallRecord:
    step: str
    model: str
    tokens_in: int
    tokens_out: int
    latency_seconds: float
    run_id: uuid.UUID | None = None


class Store(Protocol):
    async def get_cached(self, key: str) -> dict[str, Any] | None: ...
    async def set_cached(self, key: str, value: dict[str, Any]) -> None: ...
    async def log_call(self, record: CallRecord) -> None: ...


class DatabaseStore:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self._sessions = sessions

    async def get_cached(self, key: str) -> dict[str, Any] | None:
        oldest = datetime.now(UTC) - timedelta(days=CACHE_DAYS)
        query = select(ResponseCache.value).where(
            ResponseCache.key == key, ResponseCache.created_at > oldest
        )
        async with self._sessions() as session:
            return await session.scalar(query)

    async def set_cached(self, key: str, value: dict[str, Any]) -> None:
        query = insert(ResponseCache).values(key=key, value=value)
        query = query.on_conflict_do_update(
            index_elements=[ResponseCache.key], set_={"value": value, "created_at": func.now()}
        )
        async with self._sessions.begin() as session:
            await session.execute(query)

    async def log_call(self, record: CallRecord) -> None:
        async with self._sessions.begin() as session:
            session.add(LlmCall(**vars(record)))
