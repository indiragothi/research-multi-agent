"""Compare the judges with a human.

1. uv run python -m evals.label export     writes evals/labels/claims.csv
2. Fill in the column `label`: supported, partial or not_supported
3. uv run python -m evals.label compare    prints how often the judges agree with you

The file does not show what the judges said, so that it cannot influence you.
"""

import csv
import json
import random
import sys

from app.agent.schemas import Claim
from app.config import get_settings
from app.database.session import get_session_factory
from app.database.store import DatabaseStore
from app.llm.runner import LlmRunner
from app.runtime import run
from app.verification.judge import Judge
from evals.cases import FOLDER, SYSTEMS, Answer, answer_path, questions
from evals.score import SCORING_MODEL

LABELS = FOLDER / "labels" / "claims.csv"
ANSWERS = FOLDER / "labels" / "claims.json"
COUNT = 50
CHOICES = {"supported", "partial", "not_supported"}


def all_claims() -> list[Claim]:
    claims = []
    for system in SYSTEMS:
        for question in questions():
            path = answer_path(system, question.id)
            if path.exists():
                answer = Answer.model_validate_json(path.read_text(encoding="utf-8"))
                claims += [claim for claim in answer.claims if claim.evidence]
    return claims


def choose(claims: list[Claim]) -> list[Claim]:
    """All failed claims up to half of the places, then random others, in mixed order.

    Failed claims are rare. Without them the file would hardly test the difficult decisions.
    """
    rng = random.Random(7)
    failed = [claim for claim in claims if claim.removed]
    others = [claim for claim in claims if not claim.removed]
    chosen = rng.sample(failed, min(len(failed), COUNT // 2))
    chosen += rng.sample(others, min(len(others), COUNT - len(chosen)))
    rng.shuffle(chosen)
    return chosen


def export() -> None:
    if LABELS.exists():
        sys.exit(f"{LABELS} already exists. Delete it yourself if you want to start again.")
    chosen = choose(all_claims())
    LABELS.parent.mkdir(exist_ok=True)
    # utf-8-sig lets Excel show special characters correctly.
    with LABELS.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["number", "claim", "quotes", "text_around", "label"])
        for number, claim in enumerate(chosen, start=1):
            quotes = "\n\n".join(item.quote for item in claim.evidence)
            context = "\n\n".join(item.context for item in claim.evidence)
            writer.writerow([number, claim.text, quotes, context, ""])
    saved = [claim.model_dump(mode="json") for claim in chosen]
    ANSWERS.write_text(json.dumps(saved, indent=1) + "\n", encoding="utf-8", newline="\n")
    print(f"{len(chosen)} claims written to {LABELS}")


def agreement(human: list[str], judge: list[str]) -> dict[str, float | int]:
    pairs = list(zip(human, judge, strict=True))
    wrongly_passed = sum(j == "supported" and h != "supported" for h, j in pairs)
    return {
        "claims": len(pairs),
        "same_label": round(sum(h == j for h, j in pairs) / len(pairs), 3),
        "same_pass_or_fail": round(
            sum((h == "supported") == (j == "supported") for h, j in pairs) / len(pairs), 3
        ),
        # The dangerous mistake: a bad claim that the judge lets through.
        "bad_claims_passed": wrongly_passed,
        "bad_claims_total": sum(h != "supported" for h in human),
    }


async def compare() -> None:
    with LABELS.open(encoding="utf-8-sig", newline="") as file:
        labels = {int(row["number"]): row["label"].strip().lower() for row in csv.DictReader(file)}
    wrong = {number: label for number, label in labels.items() if label and label not in CHOICES}
    if wrong:
        sys.exit(f"These labels are not known: {wrong}")
    claims = [Claim.model_validate(item) for item in json.loads(ANSWERS.read_text("utf-8"))]
    done = [(labels[n], claim) for n, claim in enumerate(claims, start=1) if labels.get(n)]
    print(f"{len(done)} of {len(claims)} claims are labelled")
    settings = get_settings().model_copy(update={"llm_max_attempts": 8})
    llm = LlmRunner(settings, DatabaseStore(get_session_factory()))
    judges = {
        "agent verifier": Judge(settings, llm),
        "scoring": Judge(settings, llm, [SCORING_MODEL], batch_size=3, parallel=1),
    }
    for name, judge in judges.items():
        checked = await judge.check([claim for _, claim in done], None)
        pairs = [
            (label, claim.status.value)
            for (label, _), claim in zip(done, checked, strict=True)
            if claim.status != "unverified"
        ]
        if pairs:
            print(name, json.dumps(agreement(*map(list, zip(*pairs, strict=True))), indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["export"]:
        export()
    elif sys.argv[1:] == ["compare"]:
        run(compare())
    else:
        sys.exit(__doc__)
