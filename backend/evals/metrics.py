"""Turn scores into the numbers for the README. No LLM and no network here."""

from collections import Counter
from statistics import median
from typing import Any

from evals.cases import Score


def ratio(part: float, whole: float) -> float | None:
    return round(part / whole, 3) if whole else None


def summarise(scores: list[Score]) -> dict[str, Any]:
    systems = sorted({score.system for score in scores}, reverse=True)
    summary: dict[str, Any] = {
        name: totals([s for s in scores if s.system == name]) for name in systems
    }
    # Only questions that every system has answered give a fair comparison.
    done = [{s.question_id for s in scores if s.system == name} for name in systems]
    shared = set.intersection(*done) if done else set()
    summary["same_questions_only"] = {
        name: totals([s for s in scores if s.system == name and s.question_id in shared])
        for name in systems
    }
    return summary


def totals(scores: list[Score]) -> dict[str, Any]:
    verdicts = sum((Counter(score.verdicts) for score in scores), Counter())
    first = sum((Counter(score.first_check) for score in scores), Counter())
    claims = sum(score.claims for score in scores)
    no_answer = [score.honest for score in scores if score.honest is not None]
    costs = [score.cost_usd for score in scores if score.cost_usd is not None]
    return {
        "questions": len(scores),
        "claims": claims,
        "citation_accuracy": ratio(verdicts["supported"], verdicts.total()),
        # Here a claim without a real quote counts as wrong, so inventing sources does not pay.
        "supported_of_all_claims": ratio(verdicts["supported"], claims),
        "verdicts": dict(verdicts),
        "uncited_rate": ratio(sum(score.uncited for score in scores), claims),
        "coverage": ratio(
            sum(score.key_points_found for score in scores),
            sum(score.key_points for score in scores),
        ),
        "honest_when_no_answer": f"{sum(no_answer)} of {len(no_answer)}",
        # The agent's own verifier, before it corrected anything.
        "own_first_check_supported": ratio(first["supported"], first.total()),
        "median_seconds": median(score.seconds for score in scores) if scores else None,
        "median_tokens": median(score.tokens for score in scores) if scores else None,
        "median_cost_usd": round(median(costs), 5) if costs else None,
    }
