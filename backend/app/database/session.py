"""Database connections."""

from functools import lru_cache

from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import Settings, get_settings


def database_url(settings: Settings) -> URL:
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL is not set")
    # Supabase gives a postgresql:// address. SQLAlchemy needs the driver name in it.
    return make_url(settings.database_url.get_secret_value()).set(drivername="postgresql+psycopg")


@lru_cache
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    # The Supabase session pooler allows 15 connections. With 3 for the checkpoints this makes 7,
    # so an old and a new server can run together during a deployment.
    engine = create_async_engine(
        database_url(get_settings()), pool_size=4, max_overflow=0, pool_pre_ping=True
    )
    return async_sessionmaker(engine, expire_on_commit=False)
