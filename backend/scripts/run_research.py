"""Research a question in the terminal.

Usage: uv run python -m scripts.run_research "Does RAG reduce hallucination?" [--yes]

You can edit the sub-questions before the research starts. --yes accepts them unchanged.
"""

import logging
import sys
import time

from app.agent.progress import Progress
from app.agent.schemas import State
from app.agent.service import research_service
from app.config import get_settings
from app.runtime import run


def ask_for_approval(planned: list[str]) -> list[str]:
    print("\nPress Enter to keep a sub-question, type a new text to change it, or - to remove it.")
    answers = [(text, input(f"  {text}\n  > ").strip()) for text in planned]
    return [answer or text for text, answer in answers if answer != "-"]


def show(state: State) -> None:
    numbers: dict[str, int] = {}
    print(f"\n# {state['title']}")
    headings = [state["question"], *(item.text for item in state["sub_questions"])]
    for position, heading in enumerate(headings):
        print(f"\n## {heading}")
        claims = [c for c in state["claims"] if c.sub_question == position and not c.removed]
        for claim in claims:
            marks = {numbers.setdefault(item.url, len(numbers) + 1) for item in claim.evidence}
            print(f"- {claim.text} {sorted(marks)} ({claim.status})")
            for item in claim.evidence:
                print(f'    "{item.quote}"')
        if not claims:
            print("- Not enough evidence was found.")
        elif position in state["thin_evidence"]:
            print("  (thin evidence)")
    print("\n## Where sources disagree")
    for item in state["disagreements"]:
        print(f"- {item['topic']}")
        for position in item["positions"]:
            print(f"    {position['view']} ({', '.join(s['url'] for s in position['sources'])})")
    if not state["disagreements"]:
        print("- No disagreement found.")
    print("\n## Checker")
    print("First check:", state["first_check"])
    for claim in state["claims"]:
        if claim.removed:
            print(f"- removed ({claim.status}): {claim.text}\n    why: {claim.reason}")
    print("\n## Sources")
    for url, number in numbers.items():
        print(f"[{number}] {url}")
    print("\nLimits hit:", ", ".join(dict.fromkeys(state.get("limits_hit", []))) or "none")


async def main(question: str, accept: bool) -> None:
    started = time.monotonic()

    def tell(news: Progress) -> None:
        place = f"question {news['question']}: " if "question" in news else ""
        print(f"[{time.monotonic() - started:5.0f}s] {place}{news['message']}", flush=True)

    async with research_service(get_settings()) as service:
        run_id = await service.create(question)
        async for message in service.plan(run_id, question):
            tell(message)
        planned = [item.text for item in (await service.state(run_id))["sub_questions"]]
        for text in planned:
            print("  -", text)
        approved = planned if accept else ask_for_approval(planned)
        async for message in service.approve(run_id, approved):
            tell(message)
        show(await service.state(run_id))
        print("Run:", run_id)


if __name__ == "__main__":
    arguments = [item for item in sys.argv[1:] if item != "--yes"]
    if len(arguments) != 1:
        sys.exit(__doc__)
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    run(main(arguments[0], "--yes" in sys.argv))
