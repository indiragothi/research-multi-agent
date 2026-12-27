import httpx
import pytest

from app.config import Settings
from app.retrieval.search import Search

pytestmark = pytest.mark.anyio

ARXIV = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2005.11401v4</id><title>Retrieval
 Augmented</title><summary> A
 summary. </summary></entry></feed>"""


def reply(request: httpx.Request) -> httpx.Response:
    if "arxiv" in request.url.host:
        return httpx.Response(200, text=ARXIV)
    if "wikipedia" in request.url.host:
        item = {"title": "RAG", "pageid": 7, "snippet": '<span class="m">RAG</span> &amp; more'}
        return httpx.Response(200, json={"query": {"search": [item]}})
    return httpx.Response(500)


async def test_results_are_cleaned_and_one_failure_is_tolerated(store) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return reply(request)

    settings = Settings(_env_file=None, tavily_api_key="fake", wikipedia_contact="contact")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        search = Search(settings, store, client)
        arxiv, wikipedia = await search.all("what is RAG")
        assert (arxiv.url, arxiv.title) == (
            "https://arxiv.org/abs/2005.11401v4",
            "Retrieval Augmented",
        )
        assert arxiv.snippet == "A summary."
        assert wikipedia.snippet == "RAG & more"

        # Successful searches are cached, the failed one is tried again.
        assert len(requests) == 3
        await search.all("what is RAG")
        assert len(requests) == 4


async def test_arxiv_falls_back_to_any_word_and_pauses_between_requests(store) -> None:
    queries, waits = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["search_query"])
        found = " OR " in queries[-1]
        return httpx.Response(200, text=ARXIV if found else "<feed></feed>")

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        search = Search(Settings(_env_file=None), store, client, sleep)
        assert len(await search.arxiv("what is RAG fusion")) == 1
    assert queries == ["all:rag AND all:fusion", "all:rag OR all:fusion"]
    assert waits[1] > 2


async def test_wikipedia_is_skipped_without_a_contact(store) -> None:
    hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return reply(request)

    settings = Settings(_env_file=None, tavily_api_key="fake")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await Search(settings, store, client).all("RAG")
    assert not any("wikipedia" in host for host in hosts)


async def test_busy_wikipedia_is_asked_again(store) -> None:
    waits = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": {}}) if not waits else reply(request)

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    settings = Settings(_env_file=None, wikipedia_contact="contact")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        assert len(await Search(settings, store, client, sleep).wikipedia("RAG")) == 1


async def test_arxiv_gets_a_break_after_too_many_requests(store) -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        search = Search(Settings(_env_file=None), store, client)
        with pytest.raises(httpx.HTTPStatusError):
            await search.arxiv("RAG")
        with pytest.raises(RuntimeError):
            await search.arxiv("RAG again")
    assert len(requests) == 1
