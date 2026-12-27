"""Check in code, without an LLM, that a quote really exists in a text."""

import re
import unicodedata
from functools import lru_cache

SAME_CHARACTERS = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'}
    | dict.fromkeys("\u2010\u2011\u2012\u2013\u2014", "-")
)
BULLET = re.compile(r"^[ \t]*[-*\u2022][ \t]+", re.MULTILINE)
MIN_QUOTE_CHARS = 15
MAX_CONTEXT_CHARS = 500


def find_quote(text: str, quote: str, min_chars: int = MIN_QUOTE_CHARS) -> tuple[int, int] | None:
    """Start and end of the quote. Only the formatting may differ, never a word or a number."""
    wanted = plain(quote)[0].strip()
    if len(wanted) < min_chars:
        return None
    content, positions = plain(text)
    start = content.find(wanted)
    if start == -1:
        return None
    return positions[start], positions[start + len(wanted) - 1] + 1


@lru_cache(maxsize=64)
def plain(text: str) -> tuple[str, list[int]]:
    """The text without formatting, and the original position of each remaining character.

    Ignores case, spacing, list marks, bold marks, and the style of letters, quotes and dashes.
    """
    marks = {i for found in BULLET.finditer(text) for i in range(*found.span())}
    characters: list[str] = []
    positions: list[int] = []
    for position, original in enumerate(text):
        if original == "*" or (position in marks and not original.isspace()):
            continue
        simple = unicodedata.normalize("NFKC", original).translate(SAME_CHARACTERS).casefold()
        for character in simple:
            if character.isspace():
                if characters and characters[-1] == " ":
                    continue
                character = " "
            characters.append(character)
            positions.append(position)
    return "".join(characters), positions


def context_of(text: str, span: tuple[int, int]) -> str:
    """The paragraph around the quote."""
    start, end = span
    first = max(text.rfind("\n", 0, start) + 1, start - MAX_CONTEXT_CHARS)
    line_end = text.find("\n", end)
    last = min(line_end if line_end != -1 else len(text), end + MAX_CONTEXT_CHARS)
    return text[first:last].strip()
