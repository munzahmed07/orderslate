"""Catalogue loading and the unit vocabulary (deterministic business rules)."""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path

from orderslate.models import CatalogItem

DATA = Path(__file__).resolve().parents[1] / "data"

# Words customers use for a case of goods ("peti") vs a single selling unit.
CASE_WORDS = {"peti", "petti", "case", "cases", "carton", "cartoon", "dabba", "box", "pet"}
UNIT_WORDS = {
    "pc", "pcs", "piece", "pieces", "nos", "no", "packet", "packets", "pkt", "pkts", "pack", "packs",
    "bottle", "bottles", "tin", "tins", "jar", "jars", "bag", "bags", "bori", "pouch", "pouches", "unit", "units",
}
DOZEN_WORDS = {"dozen", "darjan", "dz"}
WEIGHT_WORDS = {"kg": 1000, "kgs": 1000, "kilo": 1000, "kilos": 1000, "g": 1, "gm": 1, "gms": 1, "gram": 1, "grams": 1}
VOLUME_WORDS = {"l": 1000, "ltr": 1000, "litre": 1000, "liter": 1000, "litres": 1000, "ml": 1}

# Quantities large enough that a human must confirm them before the order is stored.
MAX_CASES_WITHOUT_CONFIRM = 50
MAX_UNITS_WITHOUT_CONFIRM = 600


@lru_cache(maxsize=4)
def load_catalog(path: str | None = None) -> tuple[CatalogItem, ...]:
    p = Path(path) if path else DATA / "catalog.csv"
    items = []
    with p.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            items.append(CatalogItem(
                sku=row["sku"], name=row["name"], brand=row["brand"], category=row["category"],
                pack_qty=float(row["pack_qty"]), pack_unit=row["pack_unit"], case_size=int(row["case_size"]),
                price_inr=float(row["price_inr"]),
                aliases=[a.strip().lower() for a in row["aliases"].split("|") if a.strip()],
            ))
    return tuple(items)


def by_sku(items: tuple[CatalogItem, ...]) -> dict[str, CatalogItem]:
    return {i.sku: i for i in items}
