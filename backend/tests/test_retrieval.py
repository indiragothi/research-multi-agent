import json
import uuid

import httpx
import pytest

from app.config import Settings
from app.retrieval.chunk import TextChunk, pick_best, split_sources
from app.retrieval.embed import Embedder, EmbeddingError
from app.retrieval.retriever import Passage, full_text_urls, fuse, with_papers
from app.retrieval.search import SearchResult

pytestmark = pytest.mark.anyio


def test_fusion_prefers_items_found_by_both_searches() -> None:
    assert fuse([["a", "b", "c"], ["b", "d"]]) == ["b", "a", "d", "c"]
    assert fuse([[], []]) == []


def test_split_removes_repeated_text() -> None:
    assert split_sources(["same text", "same text", "other"]) == [
        TextChunk(0, "same text"),
        TextChunk(2, "other"),
    ]


def test_pick_best_keeps_matching_chunks_and_respects_the_limit() -> None:
    chunks = [TextChunk(0, f"cooking recipe number {i}") for i in range(200)]
    match = TextChunk(1, "chunking strategy for retrieval")
    picked = pick_best([*chunks, match], "best chunking strategy", 60)
    assert len(picked) == 60
    assert picked[0] == match


def test_pick_best_does_not_let_one_source_take_everything() -> None:
    strong = [TextChunk(0, "rag rag rag") for _ in range(10)]
    weak = [TextChunk(1, "rag and many other different words here") for _ in range(10)]
    picked = pick_best(strong + weak, "rag", 6)
    assert [chunk.source for chunk in picked].count(1) == 3


def embedder(replies: list[httpx.Response], waits: list[float], sent: list) -> Embedder:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)["requests"]
        sent.append([item["content"]["parts"][0]["text"] for item in body])
        if replies:
            return replies.pop(0)
        return httpx.Response(200, json={"embeddings": [{"values": [1.0]} for _ in body]})

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return Embedder(Settings(_env_file=None, google_api_key="fake"), client, sleep)


async def test_embedding_waits_on_the_minute_limit_and_batches() -> None:
    waits, sent = [], []
    limit = httpx.Response(429, text="requests per minute limit. Please retry in 5s.")
    vectors = await embedder([limit], waits, sent).documents([("T", "x")] * 25)
    assert len(vectors) == 25
    assert waits == [6]
    assert [len(batch) for batch in sent] == [20, 20, 5]
    assert sent[0][0] == "title: T | text: x"


async def test_embedding_stops_on_the_daily_limit() -> None:
    waits, sent = [], []
    limit = httpx.Response(429, text="EmbedContentRequestsPerDay. Please retry in 5s.")
    with pytest.raises(EmbeddingError):
        await embedder([limit], waits, sent).question("q")
    assert waits == []


def test_an_older_paper_has_a_second_address_for_its_full_text() -> None:
    paper = SearchResult(title="", url="https://arxiv.org/abs/2307.03172", snippet="", type="arxiv")
    assert full_text_urls(paper) == [
        "https://arxiv.org/html/2307.03172",
        "https://ar5iv.labs.arxiv.org/html/2307.03172",
    ]
    page = paper.model_copy(update={"url": "https://example.com", "type": "web"})
    assert full_text_urls(page) == ["https://example.com"]


def test_papers_keep_two_places_among_the_passages() -> None:
    def ranked(*types: str) -> list[Passage]:
        return [
            Passage(uuid.uuid4(), uuid.uuid4(), "", "", str(place), kind)
            for place, kind in enumerate(types)
        ]

    def places(passages: list[Passage]) -> list[str]:
        return [passage.text for passage in with_papers(passages, limit=4)]

    assert places(ranked("web", "web", "web", "web", "arxiv", "arxiv", "arxiv")) == list("0145")
    assert places(ranked("arxiv", "arxiv", "arxiv", "web", "web")) == list("0123")
    assert places(ranked("web", "web", "web", "web", "web")) == list("0123")
