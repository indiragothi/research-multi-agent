"""Start, approve, watch, read and delete reports."""

import json
import time
import uuid
from collections.abc import AsyncIterator, Mapping
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from app.api.deps import ServicesDep, UserDep
from app.api.schemas import Approval, NewRun, RunDetail, RunSummary
from app.database.users import LimitError

router = APIRouter(prefix="/runs")
# The same answer for a missing run and another user's run, so that ids reveal nothing.
NOT_FOUND = HTTPException(404, "This report does not exist.")


@router.post("", status_code=201)
async def start(body: NewRun, user: UserDep, services: ServicesDep) -> dict[str, uuid.UUID]:
    try:
        run_id = await services.users.start_report(user.id, body.question)
    except LimitError as error:
        raise HTTPException(429, str(error)) from error
    services.manager.plan(run_id, body.question)
    return {"id": run_id}


@router.get("")
async def history(user: UserDep, services: ServicesDep) -> list[RunSummary]:
    return await services.history.runs(user.id)


@router.get("/{run_id}")
async def read(run_id: uuid.UUID, user: UserDep, services: ServicesDep) -> RunDetail:
    run = await services.history.run(run_id, user.id)
    if run is None:
        raise NOT_FOUND
    return run


@router.post("/{run_id}/approve", status_code=202)
async def approve(
    run_id: uuid.UUID, body: Approval, user: UserDep, services: ServicesDep
) -> dict[str, str]:
    if await services.history.status(run_id, user.id) is None:
        raise NOT_FOUND
    await services.manager.settle(run_id)
    if not await services.history.approve(run_id, user.id):
        raise HTTPException(409, "This report is not waiting for approval.")
    services.manager.research(run_id, body.sub_questions)
    return {"status": "researching"}


@router.get("/{run_id}/events")
async def events(run_id: uuid.UUID, user: UserDep, services: ServicesDep) -> StreamingResponse:
    if await services.history.status(run_id, user.id) is None:
        raise NOT_FOUND

    async def stream() -> AsyncIterator[str]:
        # Lets the browser show correct times even if its own clock is wrong.
        yield event("clock", {"now": time.time()})
        async for message in services.manager.watch(run_id):
            # A line with only a comment keeps the connection open.
            yield ": waiting\n\n" if message is None else event("progress", message)
        status = await services.history.status(run_id, user.id)
        yield event("end", {"status": status or "deleted"})

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(stream(), media_type="text/event-stream", headers=headers)


@router.delete("/{run_id}", status_code=204)
async def delete(run_id: uuid.UUID, user: UserDep, services: ServicesDep) -> None:
    if await services.history.status(run_id, user.id) is None:
        raise NOT_FOUND
    await services.manager.forget(run_id)
    await services.history.delete(run_id, user.id)


def event(name: str, data: Mapping[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"
