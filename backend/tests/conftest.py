import socket
from typing import Any

import pytest

from app.database.store import CallRecord


class MemoryStore:
    """Stands in for the database in tests."""

    def __init__(self) -> None:
        self.cache: dict[str, dict[str, Any]] = {}
        self.calls: list[CallRecord] = []

    async def get_cached(self, key: str) -> dict[str, Any] | None:
        return self.cache.get(key)

    async def set_cached(self, key: str, value: dict[str, Any]) -> None:
        self.cache[key] = value

    async def log_call(self, record: CallRecord) -> None:
        self.calls.append(record)


@pytest.fixture
def store() -> MemoryStore:
    return MemoryStore()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def unused_tcp_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]
