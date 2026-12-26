"""Turn text into vectors with Gemini.

gemini-embedding-2 has no task setting. The task is written into the text instead, and
questions and documents use different forms.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

import httpx

from app.config import Settings
from app.retry import is_daily_limit, retry_seconds

logger = logging.getLogger(__name__)

BATCH_SIZE = 20
ATTEMPTS = 4


class EmbeddingError(Exception):
    """The texts could not be embedded."""


class Embedder:
    def __init__(
        self,
        settings: Settings,
        client: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._client = client
        self._sleep = sleep
        # Researchers run in parallel but share one quota, so batches go one at a time.
        self._lock = asyncio.Lock()

    async def question(self, text: str) -> list[float]:
        return (await self._embed([f"task: question answering | query: {text}"]))[0]

    async def documents(self, items: list[tuple[str, str]]) -> list[list[float]]:
        """Embed (title, text) pairs."""
        texts = [f"title: {title or 'none'} | text: {text}" for title, text in items]
        vectors = []
        for start in range(0, len(texts), BATCH_SIZE):
            vectors += await self._embed(texts[start : start + BATCH_SIZE])
        return vectors

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        if self._settings.google_api_key is None:
            raise EmbeddingError("GOOGLE_API_KEY is not set")
        model = f"models/{self._settings.embedding_model}"
        requests = [
            {
                "model": model,
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": self._settings.embedding_dimensions,
            }
            for text in texts
        ]
        problem = ""
        async with self._lock:
            for attempt in range(1, ATTEMPTS + 1):
                try:
                    response = await self._client.post(
                        f"{self._settings.gemini_base_url}/{model}:batchEmbedContents",
                        headers={
                            "x-goog-api-key": self._settings.google_api_key.get_secret_value()
                        },
                        json={"requests": requests},
                    )
                except httpx.TransportError as error:
                    problem, wait = type(error).__name__, 2.0**attempt
                else:
                    if response.status_code == 200:
                        return [item["values"] for item in response.json()["embeddings"]]
                    problem = f"HTTP {response.status_code}: {response.text[:300]}"
                    if response.status_code == 429 and not is_daily_limit(response.text):
                        wait = retry_seconds(response.text) or 20.0
                    elif response.status_code >= 500:
                        wait = 2.0**attempt
                    else:
                        break
                if attempt < ATTEMPTS:
                    logger.info("embedding waits %.0f seconds", wait)
                    await self._sleep(wait)
        raise EmbeddingError(problem)
