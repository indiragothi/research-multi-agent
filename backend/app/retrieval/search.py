"""Search the web (Tavily), arXiv and Wikipedia."""

import asyncio
import hashlib
import html
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from defusedxml import ElementTree
from pydantic import BaseModel

from app.config import Settings
from app.database.store import Store
from app.retrieval.words import keywords

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "research-agent/0.1"}
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV_PAUSE_SECONDS = 3  # arXiv asks for at most one request every three seconds
ARXIV_BREAK_SECONDS = 60  # after "too many requests"; the other providers go on meanwhile


def wikipedia_headers(settings: Settings) -> dict[str, str]:
    """Wikipedia refuses automated clients that give no contact address."""
    return {"User-Agent": f"research-agent/0.1 ({settings.wikipedia_contact})"}


def describe(error: BaseException) -> str:
    """A short text for the log, without the request address."""
    if isinstance(error, httpx.HTTPStatusError):
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str
    type: str


class Search:
    def __init__(
        self,
        settings: Settings,
        store: Store,
        client: httpx.AsyncClient,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._settings = settings
        self._store = store
        self._client = client
        self._sleep = sleep
        self._arxiv_lock = asyncio.Lock()
        self._arxiv_ready_at = 0.0

    async def all(self, query: str, limit: int = 4) -> list[SearchResult]:
        """Results from every configured provider. One failing provider does not stop the others."""
        names = ["tavily", "arxiv"]
        if self._settings.wikipedia_contact:
            names.append("wikipedia")
        answers = await asyncio.gather(
            *(getattr(self, name)(query, limit) for name in names), return_exceptions=True
        )
        results = []
        for name, answer in zip(names, answers, strict=True):
            if isinstance(answer, BaseException):
                logger.warning("%s search failed: %s", name, describe(answer))
            else:
                results.extend(answer)
        return results

    async def tavily(self, query: str, limit: int = 4) -> list[SearchResult]:
        return await self._cached("tavily", query, limit, self._tavily)

    async def arxiv(self, query: str, limit: int = 4) -> list[SearchResult]:
        return await self._cached("arxiv", query, limit, self._arxiv)

    async def wikipedia(self, query: str, limit: int = 4) -> list[SearchResult]:
        return await self._cached("wikipedia", query, limit, self._wikipedia)

    async def _cached(
        self,
        name: str,
        query: str,
        limit: int,
        search: Callable[[str, int], Awaitable[list[SearchResult]]],
    ) -> list[SearchResult]:
        key = "search:" + hashlib.sha256(f"{name}|{limit}|{query}".encode()).hexdigest()
        cached = await self._store.get_cached(key)
        if cached is not None:
            return [SearchResult.model_validate(item) for item in cached["results"]]
        results = await search(query, limit)
        await self._store.set_cached(key, {"results": [item.model_dump() for item in results]})
        return results

    async def _tavily(self, query: str, limit: int) -> list[SearchResult]:
        if self._settings.tavily_api_key is None:
            raise RuntimeError("TAVILY_API_KEY is not set")
        key = self._settings.tavily_api_key.get_secret_value()
        response = await self._client.post(
            "https://api.tavily.com/search",
            headers={"Authorization": f"Bearer {key}"},
            json={"query": query, "max_results": limit},
        )
        response.raise_for_status()
        return [
            SearchResult(
                title=item["title"],
                url=item["url"],
                snippet=html.unescape(item["content"]),
                type="web",
            )
            for item in response.json()["results"]
        ]

    async def _arxiv(self, query: str, limit: int) -> list[SearchResult]:
        terms = [f"all:{word}" for word in keywords(query)[:8]]
        # Papers that contain every word are the best match. Any word is the second choice.
        return await self._arxiv_query(" AND ".join(terms), limit) or await self._arxiv_query(
            " OR ".join(terms), limit
        )

    async def _arxiv_query(self, search_query: str, limit: int) -> list[SearchResult]:
        async with self._arxiv_lock:
            wait = self._arxiv_ready_at - time.monotonic()
            if wait > ARXIV_PAUSE_SECONDS:
                raise RuntimeError("arXiv asked for a break")
            await self._sleep(max(0, wait))
            response = await self._client.get(
                "https://export.arxiv.org/api/query",
                headers=HEADERS,
                params={
                    "search_query": search_query,
                    "max_results": limit,
                    "sortBy": "relevance",
                },
            )
            busy = response.status_code == 429
            pause = ARXIV_BREAK_SECONDS if busy else ARXIV_PAUSE_SECONDS
            self._arxiv_ready_at = time.monotonic() + pause
        response.raise_for_status()
        results = []
        for entry in ElementTree.fromstring(response.content).iter(f"{ATOM}entry"):
            title, url, summary = (
                " ".join(entry.findtext(f"{ATOM}{tag}", "").split())
                for tag in ("title", "id", "summary")
            )
            url = url.replace("http://", "https://")
            results.append(SearchResult(title=title, url=url, snippet=summary, type="arxiv"))
        return results

    async def _wikipedia(self, query: str, limit: int) -> list[SearchResult]:
        # When it is busy, Wikipedia answers with status 200 and an error instead of results.
        data = await self._wikipedia_query(query, limit)
        if "query" not in data:
            await self._sleep(2)
            data = await self._wikipedia_query(query, limit)
        return [
            SearchResult(
                title=item["title"],
                url=f"https://en.wikipedia.org/?curid={item['pageid']}",
                snippet=html.unescape(re.sub(r"<[^>]+>", "", item["snippet"])),
                type="wikipedia",
            )
            for item in data["query"]["search"]
        ]

    async def _wikipedia_query(self, query: str, limit: int) -> dict[str, Any]:
        response = await self._client.get(
            "https://en.wikipedia.org/w/api.php",
            headers=wikipedia_headers(self._settings),
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": limit,
                "format": "json",
            },
        )
        response.raise_for_status()
        return response.json()
