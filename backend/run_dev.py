"""Local development server: `uv run python run_dev.py`.

Docker on Render runs uvicorn directly.
"""

import uvicorn

from app.runtime import run

if __name__ == "__main__":
    run(
        uvicorn.Server(
            uvicorn.Config("app.main:app", host="127.0.0.1", port=8000, timeout_graceful_shutdown=3)
        ).serve()
    )
