"""Saves the graph's state in Postgres, so a run survives a server restart."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from app.agent.schemas import Claim, Evidence, Gap, SubQuestion
from app.config import Settings
from app.database.models import ClaimStatus

# Only these classes may be created when a saved state is loaded.
SAVED_TYPES = [
    (cls.__module__, cls.__name__) for cls in (SubQuestion, Evidence, Gap, Claim, ClaimStatus)
]
TABLES = ("checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations")


def serializer() -> JsonPlusSerializer:
    return JsonPlusSerializer(allowed_msgpack_modules=SAVED_TYPES)


@asynccontextmanager
async def postgres_checkpointer(settings: Settings) -> AsyncIterator[AsyncPostgresSaver]:
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL is not set")
    options = {"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row}
    async with AsyncConnectionPool(
        settings.database_url.get_secret_value(), min_size=1, max_size=3, kwargs=options
    ) as pool:
        saver = AsyncPostgresSaver(pool, serde=serializer())
        await saver.setup()
        async with pool.connection() as connection:
            # LangGraph creates these tables, so Alembic cannot protect them.
            open_tables = await connection.execute(
                "SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                "AND relname = ANY(%s) AND NOT relrowsecurity",
                [list(TABLES)],
            )
            for row in await open_tables.fetchall():
                await connection.execute(f"ALTER TABLE {row['relname']} ENABLE ROW LEVEL SECURITY")
        yield saver
