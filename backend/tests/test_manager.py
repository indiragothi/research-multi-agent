import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.agent.manager import RunManager
from app.database.models import RunStatus

pytestmark = pytest.mark.anyio


class Fakes:
    """Stands in for the service and all repositories."""

    def __init__(self) -> None:
        self.given_back, self.failed, self.log = [], [], []
        self.interrupted, self.saved = [], {}
        self.gate = asyncio.Event()
        self.running = self.most_running = 0

    async def plan(self, run_id, question):
        self.log.append("plan")
        yield {"message": "planning"}

    async def approve(self, run_id, sub_questions):
        self.running += 1
        self.most_running = max(self.most_running, self.running)
        try:
            yield {"message": "researching"}
            await self.gate.wait()
            yield {"message": "ready"}
        finally:
            self.running -= 1

    async def resume(self, run_id):
        self.log.append("resume")
        yield {"message": "resumed"}

    async def state(self, run_id):
        return self.saved.get(run_id, {})

    async def forget(self, run_id):
        self.log.append("forget")

    async def give_back(self, run_id):
        self.given_back.append(run_id)

    async def set_status(self, run_id, status, **values):
        self.failed.append((run_id, status))

    async def interrupted_runs(self):
        return self.interrupted

    def manager(self) -> RunManager:
        return RunManager(self, self, self, self, parallel=1)


async def settle() -> None:
    for _ in range(10):
        await asyncio.sleep(0)


async def test_late_viewer_gets_all_messages_and_the_end() -> None:
    fakes = Fakes()
    manager, run_id = fakes.manager(), uuid.uuid4()
    manager.research(run_id, ["a"])
    await settle()

    async def view() -> list[str | None]:
        return [item["message"] async for item in manager.watch(run_id)]

    viewers = [asyncio.create_task(view()) for _ in range(2)]
    await settle()
    fakes.gate.set()
    assert await asyncio.gather(*viewers) == [["researching", "ready"]] * 2
    assert await view() == []


async def test_reports_wait_for_a_free_place() -> None:
    fakes = Fakes()
    manager, second = fakes.manager(), uuid.uuid4()
    manager.research(uuid.uuid4(), ["a"])
    await settle()
    manager.research(second, ["b"])
    await settle()
    assert (await anext(manager.watch(second)))["message"].startswith("Waiting")
    fakes.gate.set()
    await manager.settle(second)
    assert fakes.most_running == 1


async def test_failed_report_is_given_back_but_a_stopped_one_is_not() -> None:
    fakes = Fakes()

    async def broken(run_id, question):
        raise ValueError
        yield

    fakes.plan = broken
    manager, failed, stopped = fakes.manager(), uuid.uuid4(), uuid.uuid4()
    manager.plan(failed, "q")
    manager.research(stopped, ["a"])
    await settle()
    await manager.stop()
    assert fakes.given_back == [failed]
    assert fakes.running == 0


async def test_restart_resumes_recent_runs_only() -> None:
    fakes = Fakes()
    now = datetime.now(UTC)

    def run(status, age) -> SimpleNamespace:
        return SimpleNamespace(id=uuid.uuid4(), status=status, question="q", created_at=now - age)

    recent = run(RunStatus.RESEARCHING, timedelta(minutes=5))
    unsaved = run(RunStatus.PLANNING, timedelta(minutes=5))
    old = run(RunStatus.WRITING, timedelta(days=3))
    fakes.interrupted = [recent, unsaved, old]
    fakes.saved = {recent.id: {"question": "q"}}
    manager = fakes.manager()
    await manager.resume_interrupted()
    await settle()
    assert sorted(fakes.log) == ["plan", "resume"]
    assert fakes.failed == [(old.id, RunStatus.FAILED)]
    assert fakes.given_back == [old.id]
