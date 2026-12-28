import httpx
import pytest

from app.config import Settings
from app.retrieval.search import ARXIV_AREAS, Search

pytestmark = pytest.mark.anyio

ARXIV = """<feed xmlns="http://www.w3.org/2005/Atom"><entry>
<id>http://arxiv.org/abs/2005.11401v4</id><title>Retrieval
 Augmented</title><summary> A
 summary. </summary><published>2020-05-22T00:00:00Z</published>
<author><name>Patrick Lewis</name></author></entry></feed>"""
OPENALEX = {
    "results": [
        {
            "title": "Lost in the Middle",
            "publication_year": 2024,
            "authorships": [{"author": {"display_name": "Nelson F. Liu"}}],
            "locations": [
                {"landing_page_url": None},
                {"landing_page_url": "http://arxiv.org/abs/2307.03172v3"},
            ],
            "abstract_inverted_index": {"models": [1, 3], "Language": [0], "need": [2]},
        },
        {
            "title": "Without a page on arXiv",
            "publication_year": 2024,
            "authorships": [],
            "locations": [{"landing_page_url": "https://example.com"}],
            "abstract_inverted_index": None,
        },
    ]
}


def reply(request: httpx.Request) -> httpx.Response:
    if "arxiv" in request.url.host:
        return httpx.Response(200, text=ARXIV)
    if "openalex" in request.url.host:
        return httpx.Response(200, json=OPENALEX)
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
        paper, wikipedia = await search.all("what is RAG", "RAG")
        assert (paper.url, paper.title) == (
            "https://arxiv.org/abs/2307.03172",
            "Lost in the Middle",
        )
        assert paper.snippet == "Language models need models"
        assert (paper.authors, paper.year) == (["Nelson F. Liu"], 2024)
        assert wikipedia.snippet == "RAG & more"

        # Successful searches are cached, the failed one is tried again.
        assert len(requests) == 3
        await search.all("what is RAG", "RAG")
        assert len(requests) == 4


async def test_arxiv_falls_back_to_any_word_and_pauses_between_requests(store) -> None:
    queries, waits = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        queries.append(request.url.params["search_query"])
        found = "abs:rag OR" in queries[-1]
        return httpx.Response(200, text=ARXIV if found else "<feed></feed>")

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        search = Search(Settings(_env_file=None), store, client, sleep)
        [paper] = await search.arxiv("what is RAG fusion")
    assert (paper.url, paper.title) == ("https://arxiv.org/abs/2005.11401", "Retrieval Augmented")
    assert (paper.snippet, paper.authors, paper.year) == ("A summary.", ["Patrick Lewis"], 2020)
    assert queries == [
        f"{ARXIV_AREAS} AND (abs:rag AND abs:fusion)",
        f"{ARXIV_AREAS} AND (abs:rag OR abs:fusion)",
    ]
    assert waits[1] > 2


async def test_wikipedia_is_skipped_without_a_contact(store) -> None:
    hosts = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return reply(request)

    settings = Settings(_env_file=None, tavily_api_key="fake")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await Search(settings, store, client).all("RAG", "RAG")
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


@pytest.mark.parametrize("answer", [httpx.Response(429), httpx.Response(200, json={"results": []})])
async def test_arxiv_is_asked_if_openalex_does_not_help(store, answer) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return answer if "openalex" in request.url.host else reply(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        [paper] = await Search(Settings(_env_file=None), store, client).papers("RAG")
    assert paper.title == "Retrieval Augmented"


async def test_a_paper_from_the_web_search_is_treated_as_a_paper(store) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        urls = ["https://arxiv.org/pdf/2307.03172v3", "https://notarxiv.com/pdf/2307.03172"]
        items = [{"title": "t", "url": url, "content": "c"} for url in urls]
        return httpx.Response(200, json={"results": items})

    settings = Settings(_env_file=None, tavily_api_key="fake")
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        paper, page = await Search(settings, store, client).tavily("RAG")
    assert (paper.type, paper.url) == ("arxiv", "https://arxiv.org/abs/2307.03172")
    assert page.type == "web"
