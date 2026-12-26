"""Temporary connection checks for the first deploy. Removed at the end of Phase 1."""

import logging

import httpx
import psycopg

from app.config import Settings

logger = logging.getLogger(__name__)


async def check_database(settings: Settings) -> str:
    if settings.database_url is None:
        return "DATABASE_URL is not set"
    try:
        url = settings.database_url.get_secret_value()
        async with await psycopg.AsyncConnection.connect(url, connect_timeout=10) as conn:
            await conn.execute("SELECT 1")
    except Exception as error:
        # The message can contain the host or user name, so only the log gets it.
        logger.exception("database check failed")
        return f"failed: {type(error).__name__}"
    return "ok"


async def check_embedding(settings: Settings) -> str:
    if settings.google_api_key is None:
        return "GOOGLE_API_KEY is not set"
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.gemini_base_url}/models/{settings.embedding_model}:embedContent",
                headers={"x-goog-api-key": settings.google_api_key.get_secret_value()},
                json={
                    "content": {"parts": [{"text": "hello world"}]},
                    "outputDimensionality": settings.embedding_dimensions,
                },
            )
        response.raise_for_status()
        size = len(response.json()["embedding"]["values"])
    except httpx.HTTPStatusError as error:
        logger.error("embedding check failed: %s", error.response.text[:500])
        return f"failed: HTTP {error.response.status_code}"
    except Exception as error:
        logger.exception("embedding check failed")
        return f"failed: {type(error).__name__}"
    if size != settings.embedding_dimensions:
        return f"wrong size: got {size}, expected {settings.embedding_dimensions}"
    return "ok"
