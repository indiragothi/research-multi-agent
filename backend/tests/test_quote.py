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


def test_formatting_is_ignored_but_words_are_not() -> None:
    page = (
        "Hybrid wins.\n- **Short queries** give little signal.\n\U0001d5e7\U0001d5ee\U0001d5f8e it."
    )
    quote = "Hybrid wins. Short queries give little signal. Take it."
    assert find_quote(page, quote) == (0, len(page))
    assert find_quote("Results vary widely across datasets.", "Results vary wildly across") is None
    assert find_quote("BM25 overhead is not justified.", "BM20 overhead is not justified.") is None
