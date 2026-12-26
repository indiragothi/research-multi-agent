"""Check in code, without an LLM, that a quote really exists in a text."""

import re

SAME_CHARACTERS = str.maketrans(
    {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'}
    | dict.fromkeys("\u2010\u2011\u2012\u2013\u2014", "-")
)
MIN_QUOTE_CHARS = 15
MAX_CONTEXT_CHARS = 500


def find_quote(text: str, quote: str) -> tuple[int, int] | None:
    """Start and end of the quote, ignoring case, spacing and the style of quotes and dashes."""
    words = quote.translate(SAME_CHARACTERS).split()
    if len(" ".join(words)) < MIN_QUOTE_CHARS:
        return None
    pattern = r"\s+".join(re.escape(word) for word in words)
    # translate() swaps single characters, so positions stay the same as in the original.
    found = re.search(pattern, text.translate(SAME_CHARACTERS), re.IGNORECASE)
    return found.span() if found else None


def context_of(text: str, span: tuple[int, int]) -> str:
    """The paragraph around the quote."""
    start, end = span
    first = max(text.rfind("\n", 0, start) + 1, start - MAX_CONTEXT_CHARS)
    line_end = text.find("\n", end)
    last = min(line_end if line_end != -1 else len(text), end + MAX_CONTEXT_CHARS)
    return text[first:last].strip()
