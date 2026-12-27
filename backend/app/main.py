"""FastAPI application."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.agent.manager import RunManager
from app.agent.service import research_service
from app.api import account, runs, samples
from app.api.deps import Services
from app.auth.supabase import SupabaseAdmin
from app.auth.tokens import TokenVerifier
from app.checks import check_database, check_embedding
from app.config import Settings, get_settings
from app.database.history import HistoryRepository
from app.database.maintenance import MaintenanceRepository
from app.database.runs import RunRepository
from app.database.session import get_session_factory
from app.database.users import UserRepository

logger = logging.getLogger(__name__)
DAY_SECONDS = 24 * 60 * 60


class Health(BaseModel):
    status: str


class DependencyHealth(BaseModel):
    database: str
    embedding: str


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Connect everything at startup, and stop the background work at shutdown."""
    settings = get_settings()
    sessions = get_session_factory()
    users = UserRepository(sessions, settings)
    maintenance = MaintenanceRepository(sessions)
    async with httpx.AsyncClient() as client, research_service(settings) as service:
        admin = SupabaseAdmin(settings, client)
        manager = RunManager(
            service, users, RunRepository(sessions), maintenance, settings.max_parallel_reports
        )
        app.state.services = Services(
            settings=settings,
            tokens=TokenVerifier(settings.supabase_url),
            admin=admin,
            users=users,
            history=HistoryRepository(sessions),
            manager=manager,
        )
        await manager.resume_interrupted()
        cleaning = asyncio.create_task(clean_daily(maintenance, settings.retention_days))
        try:
            yield
        finally:
            cleaning.cancel()
            await manager.stop()


async def clean_daily(maintenance: MaintenanceRepository, days: int) -> None:
    while True:
        try:
            await maintenance.clean_up(days)
        except Exception:
            logger.exception("cleanup failed, it is tried again tomorrow")
        await asyncio.sleep(DAY_SECONDS)


app = FastAPI(title="Research Agent API", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin.rstrip("/")],
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)


@app.get("/health")
async def health() -> Health:
    return Health(status="ok")


@app.get("/health/deps")
async def health_deps(
    response: Response, settings: Annotated[Settings, Depends(get_settings)]
) -> DependencyHealth:
    result = DependencyHealth(
        database=await check_database(settings),
        embedding=await check_embedding(settings),
    )
    if (result.database, result.embedding) != ("ok", "ok"):
        response.status_code = 503
    return result


for router in (account.router, runs.router, samples.router):
    app.include_router(router)
