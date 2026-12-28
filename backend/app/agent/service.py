"""Start and continue research runs."""

import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from app.agent.checkpoints import postgres_checkpointer
from app.agent.graph import build_graph
from app.agent.nodes import Deps
from app.agent.progress import Progress
from app.agent.schemas import State
from app.config import Settings, configure_tracing
from app.database.models import RunStatus
from app.database.runs import RunRepository
from app.database.session import get_session_factory
from app.database.store import DatabaseStore, Store
from app.llm.runner import LlmRunner
from app.retrieval.embed import Embedder
from app.retrieval.fetch import page_client
from app.retrieval.retriever import Retriever
from app.retrieval.search import Search

logger = logging.getLogger(__name__)


class ResearchService:
    def __init__(self, deps: Deps, checkpointer: BaseCheckpointSaver) -> None:
        self._runs = deps.runs
        self._checkpointer = checkpointer
        self._graph = build_graph(deps, checkpointer)

    async def create(self, question: str, user_id: uuid.UUID | None = None) -> uuid.UUID:
        return await self._runs.create(question, user_id)

    def plan(self, run_id: uuid.UUID, question: str) -> AsyncIterator[Progress]:
        """Run until the sub-questions wait for approval. Gives progress messages."""
        return self._stream(run_id, State(run_id=run_id, question=question))

    def approve(self, run_id: uuid.UUID, sub_questions: list[str]) -> AsyncIterator[Progress]:
        """Continue with the approved sub-questions until the report is ready."""
        return self._stream(run_id, Command(resume=sub_questions))

    def resume(self, run_id: uuid.UUID) -> AsyncIterator[Progress]:
        """Continue an interrupted run from its last saved step."""
        return self._stream(run_id, None)

    async def state(self, run_id: uuid.UUID) -> State:
        return (await self._graph.aget_state(config(run_id))).values

    async def forget(self, run_id: uuid.UUID) -> None:
        """Delete the saved steps of a run."""
        await self._checkpointer.adelete_thread(str(run_id))

    async def _stream(self, run_id: uuid.UUID, graph_input: Any) -> AsyncIterator[Progress]:
        try:
            async for event in self._graph.astream(
                graph_input, config(run_id), stream_mode="custom"
            ):
                yield event
        except Exception as error:
            logger.exception("run %s failed", run_id)
            # Details go to the log. The user sees only the kind of error.
            await self._runs.set_status(run_id, RunStatus.FAILED, error=type(error).__name__)
            raise


def config(run_id: uuid.UUID) -> dict[str, Any]:
    return {"configurable": {"thread_id": str(run_id)}}


@asynccontextmanager
async def research_service(
    settings: Settings, store: Store | None = None
) -> AsyncIterator[ResearchService]:
    """The service with its real database, search and models."""
    configure_tracing(settings)
    sessions = get_session_factory()
    store = store or DatabaseStore(sessions)
    async with (
        httpx.AsyncClient(timeout=60) as api,
        page_client() as pages,
        postgres_checkpointer(settings) as checkpointer,
    ):
        deps = Deps(
            settings=settings,
            runs=RunRepository(sessions),
            llm=LlmRunner(settings, store),
            search=Search(settings, store, api),
            retriever=Retriever(settings, sessions, pages, Embedder(settings, api)),
        )
        yield ResearchService(deps, checkpointer)
