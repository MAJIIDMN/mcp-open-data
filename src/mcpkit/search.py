"""Small in-memory BM25 index for catalogues that have no search endpoint of their own."""

from __future__ import annotations

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")
_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = frozenset(
    [
        "a",
        "an",
        "and",
        "as",
        "at",
        "by",
        "for",
        "from",
        "in",
        "into",
        "of",
        "on",
        "or",
        "per",
        "the",
        "to",
        "with",
    ]
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


@dataclass(frozen=True)
class Hit(Generic[T]):
    item: T
    score: float


class KeywordIndex(Generic[T]):
    """BM25 over a text per item, with a bonus when the query equals the item's id."""

    def __init__(self, items: Sequence[T], text: Iterable[str], ids: Iterable[str], k1=1.2, b=0.75):
        self.items = list(items)
        self.ids = [i.lower() for i in ids]
        self.docs = [Counter(tokenize(t)) for t in text]
        if not (len(self.items) == len(self.ids) == len(self.docs)):
            raise ValueError("items, text and ids must have the same length")
        self.k1, self.b = k1, b
        self.lengths = [sum(d.values()) for d in self.docs]
        self.avg_length = (sum(self.lengths) / len(self.lengths)) if self.docs else 0.0
        df: Counter[str] = Counter()
        for doc in self.docs:
            df.update(doc.keys())
        n = len(self.docs)
        self.idf = {term: math.log(1 + (n - f + 0.5) / (f + 0.5)) for term, f in df.items()}

    def __len__(self) -> int:
        return len(self.items)

    def search(self, query: str) -> list[Hit[T]]:
        """Every item matching at least one query term, best first. Ties keep catalogue order."""
        terms = tokenize(query)
        exact = query.strip().lower()
        hits: list[tuple[float, int]] = []
        for i, doc in enumerate(self.docs):
            score = 0.0
            for term in terms:
                tf = doc.get(term, 0)
                if tf:
                    norm = 1 - self.b + self.b * self.lengths[i] / (self.avg_length or 1)
                    score += self.idf[term] * tf * (self.k1 + 1) / (tf + self.k1 * norm)
            if self.ids[i] == exact:
                score += 100.0
            if score > 0:
                hits.append((score, i))
        hits.sort(key=lambda h: (-h[0], h[1]))
        return [Hit(self.items[i], round(s, 4)) for s, i in hits]
