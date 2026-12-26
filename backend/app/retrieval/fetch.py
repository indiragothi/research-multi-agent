"""Fetch a web page and return its main text.

Links come from search results, so they are not trusted. A link could point to the server's
own network, for example http://169.254.169.254. The address is checked at the moment of
connecting, so redirects and changing DNS answers cannot get around the check.
"""

import asyncio
import ipaddress
import logging
import socket
from collections.abc import Iterable
from typing import Any

import httpcore
import httpx
import trafilatura

logger = logging.getLogger(__name__)

MAX_BYTES = 3_000_000
MAX_TEXT_CHARS = 60_000
MIN_TEXT_CHARS = 200
TIMEOUT_SECONDS = 20
ALLOWED_PORTS = {80, 443}
READABLE_TYPES = ("text/html", "application/xhtml+xml", "text/plain")


class FetchError(Exception):
    """The page cannot be used."""


class PublicOnlyBackend(httpcore.AsyncNetworkBackend):
    """Opens connections to public internet addresses only."""

    def __init__(self) -> None:
        self._backend = httpcore.AnyIOBackend()

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        if port not in ALLOWED_PORTS:
            raise FetchError("port not allowed")
        address = await public_address(host, port)
        # Connect to the checked address, not to the name, so it cannot change in between.
        return await self._backend.connect_tcp(
            address, port, timeout, local_address, socket_options
        )

    async def connect_unix_socket(self, *args: Any, **kwargs: Any) -> httpcore.AsyncNetworkStream:
        raise FetchError("not allowed")

    async def sleep(self, seconds: float) -> None:
        await self._backend.sleep(seconds)


async def public_address(host: str, port: int) -> str:
    try:
        # IPv4 only: IPv6 has several ways to wrap a private IPv4 address.
        found = await asyncio.get_running_loop().getaddrinfo(
            host, port, family=socket.AF_INET, type=socket.SOCK_STREAM
        )
    except OSError as error:
        raise FetchError("host not found") from error
    addresses = [item[4][0] for item in found]
    if not addresses or not all(is_public(address) for address in addresses):
        raise FetchError("address not allowed")
    return addresses[0]


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_global and not ip.is_multicast


def page_client() -> httpx.AsyncClient:
    """An HTTP client for untrusted links."""
    transport = httpx.AsyncHTTPTransport()
    # httpx has no public option for this. The tests fail if it stops working.
    transport._pool._network_backend = PublicOnlyBackend()
    return httpx.AsyncClient(
        transport=transport,
        trust_env=False,
        follow_redirects=True,
        max_redirects=5,
        timeout=10,
        headers={"User-Agent": "research-agent/0.1", "Accept": "text/html,text/plain"},
    )


async def fetch_text(
    client: httpx.AsyncClient, url: str, headers: dict[str, str] | None = None
) -> str:
    try:
        async with asyncio.timeout(TIMEOUT_SECONDS):
            body, content_type = await download(client, url, headers)
            text = await asyncio.to_thread(extract_text, body, content_type)
    except (httpx.HTTPError, httpx.InvalidURL, httpcore.ConnectError, TimeoutError) as error:
        raise FetchError(type(error).__name__) from error
    if len(text) < MIN_TEXT_CHARS:
        raise FetchError("no readable text")
    return text


async def download(
    client: httpx.AsyncClient, url: str, headers: dict[str, str] | None
) -> tuple[bytes, str]:
    async with client.stream("GET", url, headers=headers) as response:
        if response.status_code != 200:
            raise FetchError(f"HTTP {response.status_code}")
        content_type = response.headers.get("content-type", "").split(";")[0].strip().lower()
        if content_type not in READABLE_TYPES:
            raise FetchError(f"type not supported: {content_type or 'unknown'}")
        body = bytearray()
        async for part in response.aiter_bytes():
            body += part
            if len(body) > MAX_BYTES:
                raise FetchError("page too large")
    return bytes(body), content_type


def extract_text(body: bytes, content_type: str) -> str:
    if content_type == "text/plain":
        text = body.decode("utf-8", errors="replace")
    else:
        # Keeps the article and drops menus, footers and hidden parts.
        text = trafilatura.extract(body, include_comments=False, include_tables=True) or ""
    # Postgres cannot store the zero character.
    return text.replace("\x00", "").strip()[:MAX_TEXT_CHARS]
