"""Copy one real report and the evaluation summary into the frontend.

Usage: uv run python -m scripts.export_frontend_data <run id>

The website shows them without asking the server, which may be asleep on the free plan.
"""

import json
import sys
import uuid
from pathlib import Path

from app.database.history import HistoryRepository
from app.database.models import ResearchRun
from app.database.session import get_session_factory
from app.runtime import run
from evals.cases import QUESTIONS, RESULTS, read_lines

TARGET = Path(__file__).parents[2] / "frontend" / "src" / "data"


async def main(run_id: uuid.UUID) -> None:
    history = HistoryRepository(get_session_factory())
    # Only runs without a user: a user's report must never become public this way.
    report = await history.detail(run_id, ResearchRun.user_id.is_(None))
    if report is None:
        sys.exit("No report from a script or the evaluation has this id.")
    summary = json.loads((RESULTS / "summary.json").read_text(encoding="utf-8"))
    attacks = json.loads((RESULTS / "injection.json").read_text(encoding="utf-8"))
    results = {
        **summary["same_questions_only"],
        "all_questions": len(read_lines(QUESTIONS)),
        "attacks": attacks["attacks"],
        "attacks_blocked": attacks["blocked"],
    }
    TARGET.mkdir(exist_ok=True)
    for name, data in (("sample", report.model_dump(mode="json")), ("results", results)):
        text = json.dumps(data, indent=1, ensure_ascii=False) + "\n"
        (TARGET / f"{name}.json").write_text(text, encoding="utf-8", newline="\n")
    print(f"Written to {TARGET}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    run(main(uuid.UUID(sys.argv[1])))
