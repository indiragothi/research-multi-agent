import asyncio

import httpx
import pytest

from app.retrieval import fetch
from app.retrieval.fetch import FetchError, fetch_text, is_public, page_client

pytestmark = pytest.mark.anyio

ARTICLE = "<p>" + "Retrieval gives the model facts to read before it answers. " * 10 + "</p>"
PAGE = f"<html><body><nav>Menu</nav><article><h1>RAG</h1>{ARTICLE}</article></body></html>"


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.5", "172.16.0.1", "192.168.1.1", "169.254.169.254", "0.0.0.0"]
    + ["100.64.0.1", "224.0.0.1"],
)
def test_private_addresses_are_not_public(address: str) -> None:
    assert not is_public(address)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/",
        "http://127.0.0.1/",
        "http://2130706433/",  # 127.0.0.1 written as one number
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://93.184.215.14:8000/",
        "file:///etc/passwd",
    ],
)
async def test_unsafe_links_are_refused(url: str) -> None:
    async with page_client() as client:
        with pytest.raises(FetchError):
            await fetch_text(client, url)


async def test_the_real_client_blocks_a_running_local_server(monkeypatch, unused_tcp_port) -> None:
    """Proves that the check is really connected to httpx."""
    visits = []

    async def serve(reader, writer) -> None:
        visits.append(1)
        writer.close()

    monkeypatch.setattr(fetch, "ALLOWED_PORTS", {unused_tcp_port})
    server = await asyncio.start_server(serve, "127.0.0.1", unused_tcp_port)
    async with server, page_client() as client:
        with pytest.raises(FetchError, match="address not allowed"):
            await fetch_text(client, f"http://127.0.0.1:{unused_tcp_port}/")
    assert visits == []


def fake_site(response: httpx.Response) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response))


async def test_main_text_is_extracted() -> None:
    async with fake_site(httpx.Response(200, html=PAGE)) as client:
        text = await fetch_text(client, "https://example.com")
    assert "Retrieval gives the model facts" in text
    assert "Menu" not in text


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, html=PAGE),
        httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"}),
        httpx.Response(200, html="<p>short</p>"),
        httpx.Response(200, text="x" * (fetch.MAX_BYTES + 1)),
    ],
)
async def test_unusable_pages_are_refused(response: httpx.Response) -> None:
    async with fake_site(response) as client:
        with pytest.raises(FetchError):
            await fetch_text(client, "https://example.com")
