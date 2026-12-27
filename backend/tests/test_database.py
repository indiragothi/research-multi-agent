"""Tests on the real database. Everything happens in one transaction that is undone at the end.

They run only when asked: RUN_DB_TESTS=1 uv run pytest tests/test_database.py
"""

import os
import sys
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.agent.schemas import Claim, Evidence
from app.config import Settings, get_settings
from app.database.history import HistoryRepository
from app.database.maintenance import MaintenanceRepository
from app.database.models import Chunk, Profile, ResearchRun, RunStatus, Source, UsageEvent
from app.database.runs import RunRepository
from app.database.session import database_url
from app.database.users import REPORT_LOCK, LimitError, UserRepository

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.skipif(not os.getenv("RUN_DB_TESTS"), reason="needs RUN_DB_TESTS=1"),
]


@pytest.fixture
def anyio_backend():
    from asyncio import SelectorEventLoop

    options = {"loop_factory": SelectorEventLoop} if sys.platform == "win32" else {}
    return "asyncio", options


@pytest.fixture
async def engine():
    engine = create_async_engine(database_url(get_settings()), pool_size=2, max_overflow=0)
    yield engine
    await engine.dispose()


@pytest.fixture
async def sessions(engine):
    async with engine.connect() as connection:
        transaction = await connection.begin()
        yield async_sessionmaker(
            connection, expire_on_commit=False, join_transaction_mode="create_savepoint"
        )
        await transaction.rollback()


async def auth_user(sessions, email: str) -> uuid.UUID:
    user_id = uuid.uuid4()
    async with sessions.begin() as session:
        query = text("INSERT INTO auth.users (id, email) VALUES (:id, :email)")
        await session.execute(query, {"id": user_id, "email": email})
    return user_id


async def test_user_limit(sessions) -> None:
    async with sessions() as session:
        existing = await session.scalar(select(func.count()).select_from(Profile))
    users = UserRepository(sessions, Settings(_env_file=None, max_users=existing + 1))
    first = await auth_user(sessions, "first@test.invalid")

    async def create() -> uuid.UUID:
        return first

    async def must_not_run() -> uuid.UUID:
        raise AssertionError("no account may be made when the app is full")

    await users.sign_up("first@test.invalid", create)
    with pytest.raises(LimitError):
        await users.sign_up("second@test.invalid", must_not_run)
    # Someone who already has a place is never refused.
    await users.join(first, "first@test.invalid")


async def test_daily_limits_and_deleting(sessions) -> None:
    settings = Settings(_env_file=None, max_users=1000, global_daily_reports=1000)
    users, history = UserRepository(sessions, settings), HistoryRepository(sessions)
    ids = []
    for name in ("a", "b"):
        user_id = await auth_user(sessions, f"{name}@test.invalid")
        await users.join(user_id, f"{name}@test.invalid")
        ids.append(user_id)
    alice, bob = ids
    runs = [await users.start_report(alice, "A question?") for _ in range(3)]
    with pytest.raises(LimitError):
        await users.start_report(alice, "A fourth question?")
    assert await users.reports_left(bob) == 3

    # Deleting a report does not free a place. A failed report does.
    await history.delete(runs[0], bob)
    assert len(await history.runs(alice)) == 3
    await history.delete(runs[0], alice)
    assert len(await history.runs(alice)) == 2
    assert await users.reports_left(alice) == 0
    await users.give_back(runs[1])
    assert await users.reports_left(alice) == 1

    # Yesterday's reports do not count.
    async with sessions.begin() as session:
        yesterday = datetime.now(UTC) - timedelta(days=1)
        await session.execute(
            update(UsageEvent).where(UsageEvent.user_id == alice).values(created_at=yesterday)
        )
    assert await users.reports_left(alice) == 3

    full = Settings(_env_file=None, global_daily_reports=0)
    with pytest.raises(LimitError, match="The app"):
        await UserRepository(sessions, full).start_report(bob, "A question?")


async def test_report_survives_the_cleanup(sessions) -> None:
    users = UserRepository(sessions, Settings(_env_file=None, max_users=1000))
    history, runs = HistoryRepository(sessions), RunRepository(sessions)
    user_id = await auth_user(sessions, "a@test.invalid")
    await users.join(user_id, "a@test.invalid")
    run_id = await users.start_report(user_id, "A question?")
    await runs.save_sub_questions(run_id, ["One?", "Two?"])
    await runs.set_status(run_id, RunStatus.AWAITING_APPROVAL)
    assert not await history.approve(run_id, uuid.uuid4())
    assert await history.approve(run_id, user_id)
    assert not await history.approve(run_id, user_id)

    source = Source(id=uuid.uuid4(), run_id=run_id, url="u", title="t", type="web", text="page")
    async with sessions.begin() as session:
        session.add(source)
        await session.flush()
        session.add(Chunk(run_id=run_id, source_id=source.id, text="x", embedding=[0.0] * 1024))
    evidence = Evidence(
        sub_question=2, source_id=source.id, url="u", title="t", quote="q", context="c", point=""
    )
    claim = Claim(sub_question=2, text="A claim", evidence=[evidence], status="supported")
    await runs.save_result(run_id, [claim], report={"title": "Title"})
    before = await history.run(run_id, user_id)
    assert (before.title, before.claims[0].sub_question) == ("Title", 2)
    assert before.claims[0].citations[0].source_id == before.sources[0].id
    assert await history.run(run_id, uuid.uuid4()) is None
    assert await history.sample(run_id) is None

    async def ended(days: int) -> tuple[int, str | None]:
        """Clean up as if the run ended so many days ago."""
        async with sessions.begin() as session:
            finished = datetime.now(UTC) - timedelta(days=days)
            await session.execute(
                update(ResearchRun).where(ResearchRun.id == run_id).values(finished_at=finished)
            )
        await MaintenanceRepository(sessions).clean_up(7)
        async with sessions() as session:
            chunks = select(func.count()).select_from(Chunk).where(Chunk.run_id == run_id)
            page = select(Source.text).where(Source.id == source.id)
            return await session.scalar(chunks), await session.scalar(page)

    assert await ended(6) == (1, "page")
    assert await ended(8) == (0, None)
    after = await history.run(run_id, user_id)
    assert after.model_dump(exclude={"finished_at"}) == before.model_dump(exclude={"finished_at"})


async def test_second_request_waits_for_the_lock(engine) -> None:
    async with engine.connect() as first, engine.connect() as second:
        await first.execute(select(func.pg_advisory_xact_lock(REPORT_LOCK)))
        attempt = select(func.pg_try_advisory_xact_lock(REPORT_LOCK))
        assert not await second.scalar(attempt)
        await first.rollback()
        assert await second.scalar(attempt)
        await second.rollback()
