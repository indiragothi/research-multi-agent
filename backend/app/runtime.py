"""Run async code with an event loop that works on this system.

Async psycopg does not work with the default event loop on Windows.
"""

import asyncio
import sys
from collections.abc import Coroutine
from typing import Any


def run[T](main: Coroutine[Any, Any, T]) -> T:
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    return asyncio.run(main, loop_factory=loop_factory)
