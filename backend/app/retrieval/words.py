"""Split text into the words that matter for keyword matching."""

import re

STOP_WORDS = set(
    "a an and are as at be by can do does for from how in is it of on or than that the this to "
    "was what when where which who why will with".split()
)


def keywords(text: str) -> list[str]:
    return [word for word in re.findall(r"\w+", text.lower()) if word not in STOP_WORDS]
