"""Vector indexes over catalogue strings (one row per SKU name or alias).

``InMemoryIndex`` is used in tests and when no database is configured.
``PgVectorIndex`` stores the same rows in Postgres with the pgvector extension, so SQL
filters (category, pack size) can sit next to the similarity search in one query.
Both return the best score per SKU.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import numpy as np

from orderslate.models import CatalogItem


class VectorIndex(Protocol):
    def search(self, query: np.ndarray, k: int) -> list[tuple[str, float]]: ...


def catalogue_rows(items: Sequence[CatalogItem]) -> list[tuple[str, str]]:
    return [(i.sku, t) for i in items for t in i.search_texts()]


def best_per_sku(pairs: list[tuple[str, float]], k: int) -> list[tuple[str, float]]:
    best: dict[str, float] = {}
    for sku, score in pairs:
        if score > best.get(sku, -1.0):
            best[sku] = score
    return sorted(best.items(), key=lambda x: -x[1])[:k]


class InMemoryIndex:
    def __init__(self, items: Sequence[CatalogItem], embedder) -> None:
        rows = catalogue_rows(items)
        self.skus = [s for s, _ in rows]
        self.matrix = embedder.embed([t for _, t in rows])

    def search(self, query: np.ndarray, k: int = 5) -> list[tuple[str, float]]:
        scores = self.matrix @ query
        order = np.argsort(-scores)[: k * 6]
        return best_per_sku([(self.skus[i], float(scores[i])) for i in order], k)


class PgVectorIndex:
    """Postgres + pgvector. Table is rebuilt from the catalogue by ``build``."""

    def __init__(self, dsn: str, dim: int) -> None:
        import psycopg
        from pgvector.psycopg import register_vector

        self.conn = psycopg.connect(dsn, autocommit=True)
        self.conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        register_vector(self.conn)
        self.dim = dim

    def build(self, items: Sequence[CatalogItem], embedder) -> int:
        rows = catalogue_rows(items)
        vecs = embedder.embed([t for _, t in rows])
        c = self.conn
        c.execute("DROP TABLE IF EXISTS catalog_vectors")
        c.execute(f"CREATE TABLE catalog_vectors (id serial PRIMARY KEY, sku text NOT NULL, "
                  f"text text NOT NULL, embedding vector({self.dim}) NOT NULL)")
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO catalog_vectors (sku, text, embedding) VALUES (%s, %s, %s)",
                [(s, t, v) for (s, t), v in zip(rows, vecs, strict=True)],
            )
        # Exact search is fine for ~250 rows; an HNSW index is shown for when the catalogue grows.
        c.execute("CREATE INDEX IF NOT EXISTS catalog_vectors_hnsw ON catalog_vectors "
                  "USING hnsw (embedding vector_cosine_ops)")
        return len(rows)

    def search(self, query: np.ndarray, k: int = 5) -> list[tuple[str, float]]:
        rows = self.conn.execute(
            "SELECT sku, 1 - (embedding <=> %s) AS score FROM catalog_vectors "
            "ORDER BY embedding <=> %s LIMIT %s",
            (query, query, k * 6),
        ).fetchall()
        # A database created with SQL_ASCII encoding hands text back as bytes; normalise it.
        return best_per_sku([(r[0].decode() if isinstance(r[0], bytes) else r[0], float(r[1])) for r in rows], k)
