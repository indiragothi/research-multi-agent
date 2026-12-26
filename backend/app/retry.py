"""Read the waiting time from a provider's rate limit message."""

import re


def retry_seconds(message: str) -> float | None:
    """Read "retry in 58.1s" (Gemini) or "try again in 1m2.5s" (Groq), plus one second."""
    found = re.search(r"(?:retry|try again) in (?:(\d+)m)?([\d.]+)(ms|s)", message)
    if found is None:
        return None
    minutes, amount, unit = found.groups()
    seconds = float(amount.rstrip(".")) / (1000 if unit == "ms" else 1)
    return int(minutes or 0) * 60 + seconds + 1


def is_daily_limit(message: str) -> bool:
    return re.search(r"per ?day|\(TPD\)|\(RPD\)", message, re.IGNORECASE) is not None
