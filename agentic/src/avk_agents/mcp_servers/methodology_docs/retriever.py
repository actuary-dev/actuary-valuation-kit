"""Deterministic BM25 and character n-gram retrieval (plan §6.3)."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from functools import lru_cache
from math import log, log1p, sqrt
from zlib import crc32

from avk_agents.schemas.docs import Passage

# Generated tables with one row per result column. Many rows say nearly the same words, and
# `get_output_column` looks one up directly.
_COLUMN_TABLES = frozenset(
    ("docs/reference/output-columns.md", "docs/reference/output-dictionary.md")
)
_WORDS = re.compile(r"\w+")
_STOPWORDS = frozenset(
    (
        "a an and are as at be by do for from how in is it of on or the to was "
        "what when where which with"
    ).split()
)


@lru_cache(maxsize=4096)
def _words(text: str) -> tuple[str, ...]:
    return tuple(word for word in _WORDS.findall(text.casefold()) if word not in _STOPWORDS)


def bm25(query: Sequence[str], documents: Sequence[Sequence[str]]) -> list[float]:
    """Score documents using BM25 with k1 = 1.2 and b = 0.75 (plan §6.3)."""
    count = len(documents)
    if not count:
        return []
    average = sum(map(len, documents)) / count or 1.0
    frequencies = [Counter(doc) for doc in documents]
    terms = dict.fromkeys(query)
    idfs = {}
    for term in terms:
        df = sum(term in counts for counts in frequencies)
        idfs[term] = log1p((count - df + 0.5) / (df + 0.5))
    scores = []
    for doc, counts in zip(documents, frequencies, strict=True):
        scale = 1.2 * (0.25 + 0.75 * len(doc) / average)
        scores.append(
            sum(idf * tf * 2.2 / (tf + scale) for term, idf in idfs.items() if (tf := counts[term]))
        )
    return scores


@lru_cache(maxsize=4096)
def _grams(text: str) -> Counter[int]:
    # Fixed buckets give the same features across Python processes and platforms.
    features: Counter[int] = Counter()
    for word in _words(text):
        padded = f" {word} "
        for n in (3, 4, 5):
            for i in range(len(padded) - n + 1):
                features[crc32(padded[i : i + n].encode("utf-8")) % 65536] += 1
    return features


def dense_scores(query: str, documents: Sequence[str]) -> list[float]:
    """Cosine of hashed character TF-IDF vectors, represented by nonzero entries (plan §6.3)."""
    vectors = [_grams(document) for document in documents]
    df: Counter[int] = Counter()
    for vector in vectors:
        df.update(vector.keys())

    def weighted(vector: Counter[int]) -> dict[int, float]:
        return {
            key: (1 + log(tf)) * (1 + log((1 + len(vectors)) / (1 + df[key])))
            for key, tf in vector.items()
        }

    q = weighted(_grams(query))
    qnorm = sqrt(sum(v * v for v in q.values()))
    scores = []
    for vector in vectors:
        d = weighted(vector)
        norm = qnorm * sqrt(sum(v * v for v in d.values()))
        scores.append(sum(v * d.get(key, 0.0) for key, v in q.items()) / norm if norm else 0.0)
    return scores


def fuse(rankings: Sequence[Sequence[int]]) -> dict[int, float]:
    """Reciprocal rank fusion with one-based ranks and k = 60 (plan §6.3)."""
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, index in enumerate(ranking, 1):
            scores[index] = scores.get(index, 0.0) + 1 / (60 + rank)
    return scores


def rank_passages(query: str, passages: Sequence[Passage], k: int) -> list[Passage]:
    """Rank matching passages without rewriting the evidence text (plan §6.3 and R7).

    The best passage of each column table keeps its rank. Its other rows follow every other
    match, so that they do not crowd out the page that explains the method.
    """
    unique = list({p.passage_id: p for p in passages}.values())
    documents = [f"{p.heading}\n{p.text}" for p in unique]

    def ranks(scores: list[float]) -> list[int]:
        return sorted(
            (i for i, score in enumerate(scores) if score > 0),
            key=lambda i: (-scores[i], unique[i].path, i),
        )

    scores = fuse(
        [
            ranks(bm25(_words(query), [_words(document) for document in documents])),
            ranks(dense_scores(query, documents)),
        ]
    )
    first: list[int] = []
    repeats: list[int] = []
    shown: set[str] = set()
    for i in sorted(scores, key=lambda i: (-scores[i], unique[i].path, i)):
        path = unique[i].path
        (repeats if path in _COLUMN_TABLES and path in shown else first).append(i)
        shown.add(path)
    top = [*first, *repeats][:k]
    return [unique[i].model_copy(update={"score": scores[i]}) for i in top]
