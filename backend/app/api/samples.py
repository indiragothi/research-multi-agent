"""Sample reports that everyone can read without an account."""

import uuid

from fastapi import APIRouter, HTTPException

from app.api.deps import ServicesDep
from app.api.schemas import RunDetail, RunSummary

router = APIRouter(prefix="/samples")


@router.get("")
async def samples(services: ServicesDep) -> list[RunSummary]:
    return await services.history.samples()


@router.get("/{run_id}")
async def sample(run_id: uuid.UUID, services: ServicesDep) -> RunDetail:
    run = await services.history.sample(run_id)
    if run is None:
        raise HTTPException(404, "This sample does not exist.")
    return run
