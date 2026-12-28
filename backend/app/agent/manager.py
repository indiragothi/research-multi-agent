"""Run reports in the background, so that they do not depend on an open browser tab."""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta

from app.agent.progress import Progress
from app.agent.service import ResearchService
from app.database.maintenance import MaintenanceRepository
from app.database.models import RunStatus
from app.database.runs import RunRepository
from app.database.users import UserRepository

logger = logging.getLogger(__name__)

HEARTBEAT_SECONDS = 15
RESUME_WITHIN = timedelta(hours=24)


class LiveRun:
    """The progress messages of one running report."""

    def __init__(self) -> None:
        self.messages: list[Progress] = []
        self.done = False
        self.changed = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    def tell(self, message: Progress) -> None:
        self.messages.append({**message, "at": round(time.time(), 1)})
        self.wake()

    def finish(self) -> None:
        self.done = True
        self.wake()

    def wake(self) -> None:
        """Wake everyone who waits now. Later waiters get a new event."""
        self.changed.set()
        self.changed = asyncio.Event()


class RunManager:
    def __init__(
        self,
        service: ResearchService,
        users: UserRepository,
        runs: RunRepository,
        maintenance: MaintenanceRepository,
        parallel: int,
    ) -> None:
        self._service = service
        self._users = users
        self._runs = runs
        self._maintenance = maintenance
        self._places = asyncio.Semaphore(parallel)
        self._live: dict[uuid.UUID, LiveRun] = {}

    def plan(self, run_id: uuid.UUID, question: str) -> None:
        self._start(run_id, self._service.plan(run_id, question))

    def research(self, run_id: uuid.UUID, sub_questions: list[str]) -> None:
        self._start(run_id, self._service.approve(run_id, sub_questions), limited=True)

    async def settle(self, run_id: uuid.UUID) -> None:
        """Planning sets its status a moment before it stops. Wait for that moment."""
        live = self._live.get(run_id)
        if live and live.task:
            await asyncio.wait({live.task}, timeout=5)

    async def resume_interrupted(self) -> None:
        """Continue the runs that a restart has stopped."""
        for run in await self._maintenance.interrupted_runs():
            if run.created_at < datetime.now(UTC) - RESUME_WITHIN:
                await self._runs.set_status(run.id, RunStatus.FAILED, error="Interrupted")
                await self._users.give_back(run.id)
            elif await self._service.state(run.id):
                planning = run.status == RunStatus.PLANNING
                self._start(run.id, self._service.resume(run.id), limited=not planning)
            else:
                # Stopped before the first step was saved.
                self.plan(run.id, run.question)

    async def watch(self, run_id: uuid.UUID) -> AsyncIterator[Progress | None]:
        """All messages from the start, then new ones. None means that nothing happened."""
        live = self._live.get(run_id)
        if live is None:
            return
        sent = 0
        while True:
            while sent < len(live.messages):
                yield live.messages[sent]
                sent += 1
            if live.done:
                return
            try:
                async with asyncio.timeout(HEARTBEAT_SECONDS):
                    await live.changed.wait()
            except TimeoutError:
                yield None

    async def forget(self, run_id: uuid.UUID) -> None:
        """Stop a run and delete its saved steps."""
        await self._cancel([run_id])
        await self._service.forget(run_id)

    async def stop(self) -> None:
        """Server shutdown. The runs keep their status and are resumed at the next start."""
        await self._cancel(list(self._live))

    async def _cancel(self, run_ids: list[uuid.UUID]) -> None:
        live = [self._live[run_id] for run_id in run_ids if run_id in self._live]
        tasks = [item.task for item in live if item.task]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _start(
        self, run_id: uuid.UUID, steps: AsyncIterator[Progress], limited: bool = False
    ) -> None:
        live = self._live[run_id] = LiveRun()
        live.task = asyncio.create_task(self._work(run_id, live, steps, limited))

    async def _work(
        self, run_id: uuid.UUID, live: LiveRun, steps: AsyncIterator[Progress], limited: bool
    ) -> None:
        try:
            if limited and self._places.locked():
                live.tell({"step": "research", "message": "Waiting for another report to finish"})
            async with self._places if limited else nullcontext():
                async for message in steps:
                    live.tell(message)
        except Exception:  # noqa: BLE001 any failure gives the report back
            # The service has logged the error and set the status.
            logger.warning("report %s failed and does not count", run_id)
            await self._users.give_back(run_id)
        finally:
            live.finish()
            if self._live.get(run_id) is live:
                del self._live[run_id]
