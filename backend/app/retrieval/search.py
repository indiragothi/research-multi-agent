"""Search the web (Tavily), research papers (OpenAlex, then arXiv) and Wikipedia."""

import asyncio
import hashlib
import html
import logging
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

import httpx
from defusedxml import ElementTree
from pydantic import BaseModel

from app.config import Settings
from app.database.store import Store
from app.retrieval.words import keywords

logger = logging.getLogger(__name__)

HEADERS = {"User-Agent": "research-agent/0.1"}
ATOM = "{http://www.w3.org/2005/Atom}"
# OpenAlex knows most papers of all fields. This filter keeps those that arXiv has as free full text.
OPENALEX_ARXIV_ONLY = "locations.source.id:S4306400194"
ARXIV_ID = re.compile(r"//(?:www\.|export\.)?arxiv\.org/(?:abs|html|pdf)/(\d{4}\.\d{4,5})")
# Without this, arXiv answers questions about AI with papers about physics and medicine.
ARXIV_AREAS = "(cat:cs.* OR cat:stat.ML)"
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
    type: Literal["web", "arxiv", "wikipedia"]
    authors: list[str] = []
    year: int | None = None


def paper_url(url: str) -> str | None:
    """The same address for every form and version of an arXiv paper."""
    found = ARXIV_ID.search(url)
    return f"https://arxiv.org/abs/{found[1]}" if found else None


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

    async def all(self, query: str, paper_query: str, limit: int = 4) -> list[SearchResult]:
        """Results from every configured provider. One failing provider does not stop the others."""
        searches = {"tavily": self.tavily(query, limit), "papers": self.papers(paper_query, limit)}
        if self._settings.wikipedia_contact:
            searches["wikipedia"] = self.wikipedia(query, limit)
        answers = await asyncio.gather(*searches.values(), return_exceptions=True)
        results = []
        for name, answer in zip(searches, answers, strict=True):
            if isinstance(answer, BaseException):
                logger.warning("%s search failed: %s", name, describe(answer))
            else:
                results.extend(answer)
        return results

    async def tavily(self, query: str, limit: int = 4) -> list[SearchResult]:
        return await self._cached("tavily", query, limit, self._tavily)

    async def papers(self, query: str, limit: int = 4) -> list[SearchResult]:
        """OpenAlex ranks papers better. arXiv's own search helps if it fails or finds nothing."""
        try:
            if found := await self._cached("openalex", query, limit, self._openalex):
                return found
        except httpx.HTTPError as error:
            logger.warning("openalex search failed: %s", describe(error))
        return await self.arxiv(query, limit)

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
        results = []
        for item in response.json()["results"]:
            paper = paper_url(item["url"])
            results.append(
                SearchResult(
                    title=item["title"],
                    url=paper or item["url"],
                    snippet=html.unescape(item["content"]),
                    type="arxiv" if paper else "web",
                )
            )
        return results

    async def _openalex(self, query: str, limit: int) -> list[SearchResult]:
        params = {
            "search": " ".join(keywords(query)[:8]),
            "filter": OPENALEX_ARXIV_ONLY,
            "per-page": limit,
            "select": "title,publication_year,authorships,locations,abstract_inverted_index",
        }
        if self._settings.openalex_api_key is not None:
            params["api_key"] = self._settings.openalex_api_key.get_secret_value()
        response = await self._client.get(
            "https://api.openalex.org/works", headers=HEADERS, params=params
        )
        response.raise_for_status()
        results = []
        for work in response.json()["results"]:
            links = (paper_url(place.get("landing_page_url") or "") for place in work["locations"])
            url = next(filter(None, links), None)
            if url is None or not work["title"]:
                continue
            results.append(
                SearchResult(
                    title=work["title"],
                    url=url,
                    snippet=abstract(work["abstract_inverted_index"] or {}),
                    type="arxiv",
                    authors=[person["author"]["display_name"] for person in work["authorships"]],
                    year=work["publication_year"],
                )
            )
        return results

    async def _arxiv(self, query: str, limit: int) -> list[SearchResult]:
        terms = [f"abs:{word}" for word in keywords(query)[:8]]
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
                    "search_query": f"{ARXIV_AREAS} AND ({search_query})",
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
            people = [person.findtext(f"{ATOM}name", "") for person in entry.iter(f"{ATOM}author")]
            results.append(
                SearchResult(
                    title=title,
                    # Papers from before 2007 have another kind of number.
                    url=paper_url(url) or url.replace("http://", "https://"),
                    snippet=summary,
                    type="arxiv",
                    authors=[name for name in people if name],
                    year=int(entry.findtext(f"{ATOM}published", "")[:4] or 0) or None,
                )
            )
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


def abstract(positions: dict[str, list[int]]) -> str:
    """OpenAlex stores an abstract as a list of its words with their places in the text."""
    words = sorted((place, word) for word, places in positions.items() for place in places)
    return " ".join(word for _, word in words)
