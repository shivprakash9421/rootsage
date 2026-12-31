"""Find the most useful runbooks and past incidents for a question.

keyword  BM25: rewards shared rare words. Exact for messages such as "Error 1290".
vector   Embeddings: compares meaning, so "cannot log in" can match "access denied".
hybrid   Both rankings merged with Reciprocal Rank Fusion.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .knowledge import Document

Embed = Callable[[str], list[float]]
METHODS = ("keyword", "vector", "hybrid")
STOP_WORDS = set("a an and are as at be been but by for from has have if in into is it its not of on or "
                 "so such than that the their then there these this to was were when which while will with".split())


@dataclass(frozen=True)
class Hit:
    document: Document
    score: float


def tokenize(text: str) -> list[str]:
    """PortInUseException -> port, use, exception. Plain numbers are dropped, since ports differ per service."""
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", text)
    words = re.findall(r"[a-z][a-z0-9]*", text.lower())
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
            for w in words if len(w) > 1 and w not in STOP_WORDS]


class KeywordIndex:
    """BM25. k1 limits the reward for repeating a word, b corrects for document length."""

    def __init__(self, texts: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.counts = [Counter(tokenize(t)) for t in texts]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.mean = sum(self.lengths) / len(texts) or 1.0
        seen = Counter(word for c in self.counts for word in c)
        self.idf = {w: math.log(1 + (len(texts) - n + 0.5) / (n + 0.5)) for w, n in seen.items()}

    def scores(self, query: str) -> list[float]:
        words = set(tokenize(query))
        return [sum(self.idf[w] * c[w] * (self.k1 + 1) / (c[w] + self.k1 * (1 - self.b + self.b * size / self.mean))
                    for w in words if w in c)
                for c, size in zip(self.counts, self.lengths)]


class VectorIndex:
    def __init__(self, texts: list[str], embed: Embed):
        self.embed = embed
        self.vectors = [_unit(embed(t)) for t in texts]

    def scores(self, query: str) -> list[float]:
        q = _unit(self.embed(query))
        return [sum(a * b for a, b in zip(q, v)) for v in self.vectors]


def _unit(vector: list[float]) -> list[float]:
    size = math.sqrt(sum(x * x for x in vector)) or 1.0
    return [x / size for x in vector]


def fuse(rankings: list[list[int]], k: int = 60) -> dict[int, float]:
    """Reciprocal Rank Fusion: only positions count, so BM25 and cosine scores need no common scale."""
    total: dict[int, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, 1):
            total[item] = total.get(item, 0.0) + 1 / (k + position)
    return total


def default_method(has_embeddings: bool) -> str:
    """Vector search scored best on the dev split, ahead of hybrid (see docs/level-2.md)."""
    return "vector" if has_embeddings else "keyword"


class Retriever:
    def __init__(self, documents: list[Document], embed: Embed | None = None, method: str | None = None):
        self.documents = documents
        self.method = method or default_method(embed is not None)
        if self.method not in METHODS:
            raise ValueError(f"Unknown method '{self.method}'.")
        if self.method != "keyword" and embed is None:
            raise ValueError(f"Method '{self.method}' needs an embedding model.")
        texts = [f"{d.title}\n{d.text}" for d in documents]
        self.indexes = []
        if self.method != "vector":
            self.indexes.append(KeywordIndex(texts))
        if self.method != "keyword":
            self.indexes.append(VectorIndex(texts, embed))

    def search(self, query: str, k: int = 3, exclude: str = "") -> list[Hit]:
        """Return the best k documents. ``exclude`` is the case being solved: it may not find itself."""
        rankings = []
        for index in self.indexes:
            scores = index.scores(query)
            allowed = [i for i, d in enumerate(self.documents) if scores[i] > 0 and d.id != f"incident/{exclude}"]
            rankings.append(sorted(allowed, key=lambda i: -scores[i]))
        fused = fuse(rankings)
        best = sorted(fused, key=lambda i: -fused[i])[:k]
        return [Hit(self.documents[i], fused[i]) for i in best]


class EmbeddingCache:
    """Remember vectors on disk, so each text is sent to the API only once."""

    def __init__(self, embed: Embed, model: str, path: Path):
        self.embed, self.model, self.path = embed, model, path
        self.vectors = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def __call__(self, text: str) -> list[float]:
        key = hashlib.sha256(f"{self.model}\n{text}".encode()).hexdigest()
        if key not in self.vectors:
            self.vectors[key] = [round(x, 6) for x in self.embed(text)]
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.vectors), encoding="utf-8")
            temporary.replace(self.path)
        return self.vectors[key]
