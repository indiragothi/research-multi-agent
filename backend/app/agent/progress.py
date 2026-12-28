"""Live news about a run, for the person who watches it."""

from typing import Literal, TypedDict

from langgraph.config import get_stream_writer

Step = Literal["plan", "research", "write", "check", "report"]
Stage = Literal["search", "read", "chunk", "embed", "quote"]


class Progress(TypedDict, total=False):
    step: Step
    message: str
    # Only for research, where several sub-questions are worked on at the same time.
    question: int
    stage: Stage
    done: bool
    quotes: int
    # Added when the message is sent: seconds since 1970, by the server's clock.
    at: float


def tell(step: Step, message: str, **details: object) -> None:
    """Send a progress message from inside the graph."""
    get_stream_writer()(Progress(step=step, message=message, **details))


def count(number: int, word: str) -> str:
    return f"{number} {word}{'' if number == 1 else 's'}"
