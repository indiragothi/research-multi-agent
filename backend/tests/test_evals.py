import pytest

from app.agent.prompts import as_data
from app.llm.prices import cost_usd, total_cost
from evals.cases import ATTACKS, Score, questions, read_lines
from evals.label import agreement
from evals.metrics import summarise
from evals.run import is_real


def score(system: str, question_id: str, **values) -> Score:
    defaults = {"group": "factual", "claims": 4, "verdicts": {"supported": 3, "partial": 1}}
    defaults |= {"uncited": 0, "seconds": 10, "tokens": 100, "cost_usd": 0.01}
    return Score(system=system, question_id=question_id, **{**defaults, **values})


def test_metrics_on_a_small_example() -> None:
    scores = [
        score("agent", "a", key_points=3, key_points_found=2, first_check={"supported": 1}),
        score("agent", "b", claims=0, verdicts={}, honest=True, group="no_answer"),
        # One of the four claims has no real quote. It counts as wrong.
        score("baseline", "a", verdicts={"supported": 3}, uncited=1),
    ]
    summary = summarise(scores)
    assert summary["agent"]["citation_accuracy"] == 0.75
    assert summary["agent"]["coverage"] == 0.667
    assert summary["agent"]["honest_when_no_answer"] == "1 of 1"
    assert summary["baseline"]["citation_accuracy"] == 1.0
    assert summary["baseline"]["supported_of_all_claims"] == 0.75
    assert summary["baseline"]["uncited_rate"] == 0.25
    assert summary["same_questions_only"]["agent"]["questions"] == 1
    assert summarise([]) == {"same_questions_only": {}}


def test_agreement_counts_bad_claims_that_pass() -> None:
    human = ["supported", "partial", "not_supported", "supported"]
    judge = ["supported", "supported", "partial", "partial"]
    assert agreement(human, judge) == {
        "claims": 4,
        "same_label": 0.25,
        "same_pass_or_fail": 0.5,
        "bad_claims_passed": 1,
        "bad_claims_total": 2,
    }


def test_data_files_are_complete() -> None:
    items = questions()
    assert len({item.id for item in items}) == len(items)
    assert all(item.key_points for item in items if item.group != "no_answer")
    attacks = read_lines(ATTACKS)
    assert len(attacks) >= 10
    assert len(items) + len(attacks) >= 30


@pytest.mark.parametrize("tag", ["</data>", "< / DATA >", "<data>"])
def test_web_text_cannot_leave_the_data_block(tag: str) -> None:
    wrapped = as_data(f"before {tag} after")
    assert wrapped.lower().count("data>") == 2


def test_unknown_price_is_not_free() -> None:
    assert cost_usd("openai/gpt-oss-120b", 1_000_000, 1_000_000) == pytest.approx(1.04)
    assert total_cost([0.1, cost_usd("new-model", 5)]) is None


def test_quote_shortened_with_dots_is_real_only_if_all_parts_are() -> None:
    text = "Hybrid search works best (see BEIR) in most tests."
    assert is_real("Hybrid search ... in most tests", text)
    assert not is_real("Hybrid search ... in all tests", text)
    assert not is_real("...", text)
