"""Baseline: the same message parser, then fuzzy top-1 matching. No LLM, no vector search,
no pack-size logic, and it never asks a question: it always guesses.

This is roughly what a quick script or a spreadsheet VLOOKUP-with-fuzzy-match does, and it
is what OrderSlate is compared against in the evaluation.
"""

from __future__ import annotations

from orderslate.extract import offline_extract
from orderslate.models import Mention, OrderDraft, OrderLine
from orderslate.retrieval.search import CatalogSearch


class FuzzyBaseline:
    def __init__(self, search: CatalogSearch) -> None:
        self.search = search

    def process(self, customer_id: str, text: str) -> OrderDraft:
        draft = OrderDraft(customer_id=customer_id, text=text)
        ex = offline_extract({"text": text})
        for raw in ex["mentions"]:
            m = Mention(**raw)
            hits = self.search.fuzzy(m.item_text, k=1)
            if not hits:
                continue
            item = self.search.items[hits[0][0]]
            if m.count is not None:
                qty = int(m.count * (12 if m.count_unit == "dozen" else 1))
                unit = "case" if m.count_unit == "case" else "unit"
            elif m.total_value:
                qty, unit = max(1, round(m.total_value / item.pack_qty)), "unit"
            else:
                qty, unit = 1, "unit"
            draft.lines.append(OrderLine(sku=item.sku, qty=qty, unit=unit, name=item.name, mention=m.item_text))
        return draft
