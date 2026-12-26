"""Collect sources for a run and find the passages that answer a question."""

import asyncio
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass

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

CANDIDATES = 20
RRF_K = 60


@dataclass(frozen=True)
class Passage:
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    title: str
    url: str
    text: str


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
        self, run_id: uuid.UUID, question: str, results: list[SearchResult], max_chunks: int
    ) -> int:
        """Fetch, split, choose, embed and store. Returns the number of stored chunks."""
        texts = await asyncio.gather(*(self._read(result) for result in results))
        chunks = pick_best(split_sources(texts), question, max_chunks)
        if not chunks:
            return 0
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
        url = result.url
        headers = wikipedia_headers(self._settings) if result.type == "wikipedia" else None
        if result.type == "arxiv":
            # The search result links to the summary page. Most papers also have a full text page.
            url = url.replace("arxiv.org/abs/", "arxiv.org/html/")
        try:
            return await fetch_text(self._pages, url, headers)
        except FetchError as error:
            logger.info("using the search extract for %s: %s", url, error)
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
            best = fuse(rankings)[:limit]
            rows = await session.execute(
                select(Chunk.id, Source.id, Source.title, Source.url, Chunk.text)
                .join(Source, Source.id == Chunk.source_id)
                .where(Chunk.id.in_(best))
            )
            passages = {row[0]: Passage(*row) for row in rows}
        return [passages[chunk_id] for chunk_id in best]


def fuse[T](rankings: list[list[T]]) -> list[T]:
    """Reciprocal rank fusion: an item scores 1 / (60 + rank) in each list it appears in.

    It uses only positions, so the two kinds of scores never need to be compared.
    """
    scores: dict[T, float] = defaultdict(float)
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] += 1 / (RRF_K + rank)
    return sorted(scores, key=lambda item: -scores[item])
