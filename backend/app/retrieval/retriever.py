"""Collect sources for a run and find the passages that answer a question."""

import asyncio
import logging
import uuid
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Chunk, Source
from app.retrieval.chunk import pick_best, split_sources
from app.retrieval.embed import Embedder
from app.retrieval.fetch import FetchError, fetch_text
from app.retrieval.search import SearchResult, wikipedia_headers
from app.retrieval.words import keywords

logger = logging.getLogger(__name__)

# Receives the name of a stage and a message for the person who watches.
Say = Callable[[str, str], None]
CANDIDATES = 20
# Places kept for papers. Blogs repeat the words of the question, so they fill the top otherwise.
PAPER_PASSAGES = 2
RRF_K = 60


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    title: str
    url: str
    text: str
    type: str = "web"


class Retriever:
    def __init__(
        self,
        settings: Settings,
        sessions: async_sessionmaker[AsyncSession],
        pages: httpx.AsyncClient,
        embedder: Embedder,
    ) -> None:
        self._settings = settings
        self._sessions = sessions
        self._pages = pages
        self._embedder = embedder

    async def collect(
        self,
        run_id: uuid.UUID,
        question: str,
        results: list[SearchResult],
        max_chunks: int,
        max_sources: int,
        say: Say = lambda stage, message: None,
    ) -> int:
        """Fetch, split, choose, embed and store. Returns the number of stored chunks."""
        async with self._sessions() as session:
            known = set(await session.scalars(select(Source.url).where(Source.run_id == run_id)))
        # The web search can find a paper that the paper search has found too.
        unique = {result.url: result for result in reversed(results) if result.url not in known}
        results = list(reversed(unique.values()))[:max_sources]
        if not results:
            return 0
        say("read", f"Reading {', '.join(dict.fromkeys(site(result.url) for result in results))}")
        texts = await asyncio.gather(*(self._read(result) for result in results))
        parts = split_sources(texts)
        chunks = pick_best(parts, question, max_chunks)
        if not chunks:
            return 0
        say("chunk", f"Split the pages into {len(parts)} chunks and kept the best {len(chunks)}")
        say("embed", f"Turning {len(chunks)} of {len(parts)} chunks into embeddings")
        vectors = await self._embedder.documents(
            [(results[chunk.source].title, chunk.text) for chunk in chunks]
        )
        sources = {
            i: Source(
                id=uuid.uuid4(),
                run_id=run_id,
                url=results[i].url,
                title=results[i].title,
                type=results[i].type,
                authors=results[i].authors,
                year=results[i].year,
                text=texts[i],
            )
            for i in {chunk.source for chunk in chunks}
        }
        async with self._sessions.begin() as session:
            session.add_all(sources.values())
            await session.flush()
            session.add_all(
                Chunk(
                    run_id=run_id,
                    source_id=sources[chunk.source].id,
                    text=chunk.text,
                    embedding=vector,
                )
                for chunk, vector in zip(chunks, vectors, strict=True)
            )
        return len(chunks)

    async def _read(self, result: SearchResult) -> str:
        """The page text, or the search engine's extract if the page cannot be read."""
        headers = wikipedia_headers(self._settings) if result.type == "wikipedia" else None
        for url in full_text_urls(result):
            try:
                return await fetch_text(self._pages, url, headers)
            except FetchError as error:
                logger.info("cannot read %s: %s", url, error)
        return result.snippet

    async def search(self, run_id: uuid.UUID, question: str, limit: int = 6) -> list[Passage]:
        """Hybrid search: vectors find the same meaning, keywords find the exact terms."""
        vector = await self._embedder.question(question)
        by_meaning = (
            select(Chunk.id)
            .where(Chunk.run_id == run_id)
            .order_by(Chunk.embedding.cosine_distance(vector))
            .limit(CANDIDATES)
        )
        words = func.to_tsquery("english", " | ".join(keywords(question)))
        by_words = (
            select(Chunk.id)
            .where(Chunk.run_id == run_id, Chunk.search_vector.op("@@")(words))
            .order_by(func.ts_rank_cd(Chunk.search_vector, words).desc())
            .limit(CANDIDATES)
        )
        async with self._sessions() as session:
            rankings = [
                list(await session.scalars(by_meaning)),
                list(await session.scalars(by_words)),
            ]
            best = fuse(rankings)
            rows = await session.execute(
                select(Chunk.id, Source.id, Source.title, Source.url, Chunk.text, Source.type)
                .join(Source, Source.id == Chunk.source_id)
                .where(Chunk.id.in_(best))
            )
            passages = {row[0]: Passage(*row) for row in rows}
        # Two researchers can store the same page, so skip repeated text.
        unique = {passages[chunk_id].text: passages[chunk_id] for chunk_id in reversed(best)}
        return with_papers(list(reversed(unique.values())), limit)


def with_papers(ranked: list[Passage], limit: int) -> list[Passage]:
    """The best passages, with at least two from papers if there are any.

    The extractor still decides if they help, so a paper on another topic is not cited.
    """
    papers = [passage for passage in ranked if passage.type == "arxiv"][:PAPER_PASSAGES]
    others = [passage for passage in ranked if passage not in papers][: limit - len(papers)]
    return [passage for passage in ranked if passage in papers or passage in others]


def full_text_urls(result: SearchResult) -> list[str]:
    """A paper links to its summary page. The full text is on arXiv or, if older, on ar5iv."""
    if result.type != "arxiv":
        return [result.url]
    paper = result.url.removeprefix("https://arxiv.org/abs/")
    return [f"https://arxiv.org/html/{paper}", f"https://ar5iv.labs.arxiv.org/html/{paper}"]


def site(url: str) -> str:
    return (urlsplit(url).hostname or url).removeprefix("www.")


def fuse[T](rankings: list[list[T]]) -> list[T]:
    """Reciprocal rank fusion: an item scores 1 / (60 + rank) in each list it appears in.

    It uses only positions, so the two kinds of scores never need to be compared.
    """
    scores: dict[T, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1 / (RRF_K + rank)
    return sorted(scores, key=lambda item: -scores[item])
