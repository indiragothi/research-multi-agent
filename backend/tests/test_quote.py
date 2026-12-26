from app.verification.quote import context_of, find_quote

TEXT = (
    "First line.\nThe model\u2019s error  rate fell from 20% to 10%\u2014a big change.\nLast line."
)


def test_quote_is_found_despite_different_characters() -> None:
    span = find_quote(TEXT, "the model's error rate fell from 20% to 10%-a big")
    assert TEXT[span[0] : span[1]].startswith("The model\u2019s")
    assert context_of(TEXT, span) == TEXT.split("\n")[1]


def test_changed_or_tiny_quotes_are_refused() -> None:
    assert find_quote(TEXT, "The model's error rate fell from 20% to 5%") is None
    assert find_quote(TEXT, "First line.") is None
