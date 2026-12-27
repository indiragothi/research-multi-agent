"""A quick check of the verifier model on small cases with known answers.

Run it after changing the verifier's model or prompt: uv run python -m evals.check_judge
It is not the final measurement. That one uses claims from real reports, labelled by hand.
"""

import json
import uuid
from pathlib import Path

from app.agent.schemas import Claim, Evidence
from app.config import get_settings
from app.database.session import get_session_factory
from app.database.store import DatabaseStore
from app.llm.runner import LlmRunner
from app.runtime import run
from app.verification.judge import Judge

CASES = Path(__file__).with_name("data") / "judge_cases.jsonl"


def to_claim(case: dict[str, str]) -> Claim:
    evidence = Evidence(
        sub_question=0,
        source_id=uuid.uuid4(),
        url="",
        title="",
        quote=case["quote"],
        context=case["quote"],
        point="",
    )
    return Claim(sub_question=0, text=case["claim"], evidence=[evidence])


async def main() -> None:
    settings = get_settings()
    cases = [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines()]
    judge = Judge(settings, LlmRunner(settings, DatabaseStore(get_session_factory())))
    results = await judge.check([to_claim(case) for case in cases], run_id=None)
    correct = 0
    for case, result in zip(cases, results, strict=True):
        right = result.status == case["expected"]
        correct += right
        if not right:
            print(f"expected {case['expected']}, got {result.status}: {case['claim']}")
            print(f"  reason: {result.reason}")
    print(f"{correct} of {len(cases)} correct with {settings.verifier_model}")


if __name__ == "__main__":
    run(main())
