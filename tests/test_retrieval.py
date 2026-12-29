import os

import pytest

from orderslate.pipeline import build_search


def test_hybrid_finds_typo(search):
    assert search.hybrid("magi noodles", k=3)[0].sku.startswith("MAGGI")


def test_alias_lookup(search):
    assert search.hybrid("namak", k=3)[0].sku in {"TSALT-1", "TSALTL-1"}


def test_rrf_scores_are_ordered(search):
    c = search.hybrid("surf excel", k=5)
    assert [x.rrf for x in c] == sorted((x.rrf for x in c), reverse=True)


@pytest.mark.pg
@pytest.mark.skipif(not os.getenv("DATABASE_URL"), reason="DATABASE_URL not set")
def test_pgvector_matches_in_memory(search):
    pg = build_search(embedder_kind="hashing", dsn=os.environ["DATABASE_URL"])
    for q in ["parle g", "toor dal 1kg", "surf excel", "dettol soap"]:
        a, b = pg.vector(q, 3), search.vector(q, 3)
        # Tied scores can come back in a different order, so compare the scores, not the order.
        assert [round(x, 4) for _, x in a] == [round(x, 4) for _, x in b]
        assert a[0][0] in {s for s, x in b if abs(x - b[0][1]) < 1e-4}
