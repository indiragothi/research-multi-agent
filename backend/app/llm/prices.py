"""Paid prices, to show what a report would cost without the free tier."""

# US dollars per million tokens (input, output). Read on 2026-12-26 from
# https://aistudio.google.com/docs/pricing and https://console.groq.com/docs/models
PRICES = {
    "openai/gpt-oss-20b": (0.17, 0.36),
    "openai/gpt-oss-120b": (0.33, 0.71),
    "qwen/qwen3.8-27b": (0.80, 4.00),
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "gemini-embedding-2": (0.20, 0.0),
}


def cost_usd(model: str, tokens_in: float, tokens_out: float = 0) -> float | None:
    """None for a model without a known price, so that an unknown cost never looks free."""
    if model not in PRICES:
        return None
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def total_cost(costs: list[float | None]) -> float | None:
    return None if None in costs else round(sum(costs), 6)
