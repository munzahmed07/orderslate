"""Hybrid catalogue search: fuzzy string matching + vector similarity, fused with RRF.

Why both: fuzzy matching is precise on names and aliases ("tata salt" vs "tata salt lite");
vector search catches spellings and word orders the aliases don't list. Reciprocal-rank
fusion combines the two rankings without having to calibrate their scores against each other.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from rapidfuzz import fuzz, process

from orderslate.models import CatalogItem
from orderslate.retrieval.index import VectorIndex, best_per_sku, catalogue_rows

RRF_K = 60


@dataclass
class Candidate:
    sku: str
    fuzzy: float  # 0-100, best over the SKU's name and aliases
    vector: float  # cosine similarity
    rrf: float


class CatalogSearch:
    def __init__(self, items: Sequence[CatalogItem], embedder, index: VectorIndex) -> None:
        self.items = {i.sku: i for i in items}
        rows = catalogue_rows(items)
        self._fuzzy_skus = [s for s, _ in rows]
        self._fuzzy_texts = [t for _, t in rows]
        self.embedder = embedder
        self.index = index

    def fuzzy(self, query: str, k: int = 5) -> list[tuple[str, float]]:
        hits = process.extract(query.lower(), self._fuzzy_texts, scorer=fuzz.WRatio, limit=k * 8)
        return best_per_sku([(self._fuzzy_skus[i], float(score)) for _, score, i in hits], k)

    def vector(self, query: str, k: int = 5) -> list[tuple[str, float]]:
        return self.index.search(self.embedder.embed([query])[0], k)

    def hybrid(self, query: str, k: int = 5, mode: str = "hybrid") -> list[Candidate]:
        fz = self.fuzzy(query, k * 2) if mode in ("hybrid", "fuzzy") else []
        vc = self.vector(query, k * 2) if mode in ("hybrid", "vector") else []
        fz_map, vc_map = dict(fz), dict(vc)
        scores: dict[str, float] = {}
        for ranking in (fz, vc):
            for rank, (sku, _) in enumerate(ranking):
                scores[sku] = scores.get(sku, 0.0) + 1.0 / (RRF_K + rank + 1)
        if mode == "hybrid":
            # Give every candidate both raw scores so the resolver can reason about margins.
            for sku in scores:
                if sku not in fz_map:
                    fz_map[sku] = float(max(fuzz.WRatio(query.lower(), t) for t in self.items[sku].search_texts()))
        ranked = sorted(scores.items(), key=lambda x: -x[1])[:k]
        return [Candidate(s, fz_map.get(s, 0.0), vc_map.get(s, 0.0), r) for s, r in ranked]
