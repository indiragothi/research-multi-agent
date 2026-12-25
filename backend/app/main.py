"""FastAPI application."""

from typing import Annotated

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from app.checks import check_database, check_embedding
from app.config import Settings, get_settings


class Health(BaseModel):
    status: str


class DependencyHealth(BaseModel):
    database: str
    embedding: str


app = FastAPI(title="Research Agent API")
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
