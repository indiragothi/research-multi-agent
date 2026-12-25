"""Local development server: `uv run python run_dev.py`.

Async psycopg does not work with the default event loop on Windows, so this picks
the selector loop there. Docker on Render runs uvicorn directly.
"""

import asyncio
import sys

import uvicorn


def main() -> None:
    server = uvicorn.Server(uvicorn.Config("app.main:app", host="127.0.0.1", port=8000))
    loop_factory = asyncio.SelectorEventLoop if sys.platform == "win32" else None
    asyncio.run(server.serve(), loop_factory=loop_factory)


if __name__ == "__main__":
    main()
