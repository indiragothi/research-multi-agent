"""Split page text into chunks and keep the ones worth embedding."""

import math
from collections import Counter
from dataclasses import dataclass

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.retrieval.words import keywords

# About 500 tokens, with an overlap so that a sentence at the border is not lost.
CHUNK_CHARS = 2000
OVERLAP_CHARS = 200

splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_CHARS, chunk_overlap=OVERLAP_CHARS)


@dataclass(frozen=True)
class TextChunk:
    source: int  # position of the source in the list being processed
    text: str


def split_sources(texts: list[str]) -> list[TextChunk]:
    seen = set()
    chunks = []
    for source, text in enumerate(texts):
        for piece in splitter.split_text(text):
            if piece not in seen:
                seen.add(piece)
                chunks.append(TextChunk(source, piece))
    return chunks


def pick_best(chunks: list[TextChunk], question: str, limit: int) -> list[TextChunk]:
    """Keep the chunks that match the question's words best, using BM25 scores.

    The embedding quota counts every text, so weak chunks are dropped before embedding.
    One source may fill at most half of the places while others still have chunks.
    """
    scores = bm25([keywords(chunk.text) for chunk in chunks], keywords(question))
    ranked = [chunks[i] for i in sorted(range(len(chunks)), key=lambda i: -scores[i])]
    per_source = Counter()
    first, rest = [], []
    for chunk in ranked:
        per_source[chunk.source] += 1
        (first if per_source[chunk.source] <= math.ceil(limit / 2) else rest).append(chunk)
    return (first + rest)[:limit]


def bm25(documents: list[list[str]], query: list[str]) -> list[float]:
    """Standard BM25: rare words count more, repeated words count less each time."""
    k1, b = 1.5, 0.75
    average = sum(map(len, documents)) / max(len(documents), 1) or 1
    counts = [Counter(document) for document in documents]
    scores = [0.0] * len(documents)
    for word in set(query):
        having = sum(word in count for count in counts)
        weight = math.log(1 + (len(documents) - having + 0.5) / (having + 0.5))
        for i, count in enumerate(counts):
            length = 1 - b + b * len(documents[i]) / average
            scores[i] += weight * count[word] * (k1 + 1) / (count[word] + k1 * length)
    return scores
