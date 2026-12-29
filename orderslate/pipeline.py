"""OrderSlate pipeline: message -> extract -> resolve -> guard -> OrderDraft.

Also the factory that wires catalogue, embedder, index, LLM and tracer from settings.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from orderslate.budget import Budget, BudgetExceeded
from orderslate.catalog import DATA, load_catalog
from orderslate.extract import EXTRACT_SYSTEM, extract_prompt
from orderslate.llm import LLMClient, LLMError
from orderslate.models import Clarification, ExtractedOrder, OrderDraft, OrderLine
from orderslate.resolve import Resolver, needs_qty_confirmation
from orderslate.retrieval.embed import get_embedder
from orderslate.retrieval.index import InMemoryIndex, PgVectorIndex
from orderslate.retrieval.search import CatalogSearch
from orderslate.trace import NullTracer, Tracer

MAX_LLM_CALLS_PER_MESSAGE = 12  # 1 extraction + up to ~10 items + slack; enforced in code


class HistoryProvider:
    """Last confirmed order per customer. Seeded from data/history.json for the demo."""

    def __init__(self, path: Path | None = None) -> None:
        p = path or DATA / "history.json"
        self._seed: dict[str, list[dict]] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        self._live: dict[str, list[dict]] = {}

    def last_order(self, customer_id: str) -> list[dict]:
        return self._live.get(customer_id) or self._seed.get(customer_id, [])

    def record(self, customer_id: str, lines: list[OrderLine]) -> None:
        self._live[customer_id] = [{"sku": ln.sku, "qty": ln.qty, "unit": ln.unit} for ln in lines]


class OrderSlate:
    def __init__(self, search: CatalogSearch, llm: LLMClient, history: HistoryProvider | None = None,
                 tracer: Tracer | None = None) -> None:
        self.search = search
        self.llm = llm
        self.resolver = Resolver(search, llm)
        self.history = history or HistoryProvider()
        self.tracer = tracer or NullTracer()

    def process(self, customer_id: str, text: str) -> OrderDraft:
        budget = Budget(max_steps=100, max_llm_calls=MAX_LLM_CALLS_PER_MESSAGE)
        draft = OrderDraft(customer_id=customer_id, text=text)
        try:
            self._process(draft, budget)
        except BudgetExceeded as exc:
            draft.clarifications.append(Clarification(mention="(whole message)", reason=f"budget: {exc}"))
        draft.llm_calls, draft.cost_usd = budget.llm_calls, round(budget.cost_usd, 6)
        self.tracer.event("draft", customer_id=customer_id, lines=[ln.model_dump() for ln in draft.lines],
                          clarifications=[c.model_dump() for c in draft.clarifications],
                          confirm_qty=draft.confirm_qty, ignored=draft.ignored_instructions,
                          llm_calls=draft.llm_calls)
        return draft

    def _process(self, draft: OrderDraft, budget: Budget) -> None:
        try:
            ex = self.llm.structured("extract_order", EXTRACT_SYSTEM, extract_prompt(draft.text), ExtractedOrder,
                                     hints={"text": draft.text}, budget=budget).value
        except LLMError as exc:
            draft.clarifications.append(Clarification(mention="(whole message)", reason=f"could not read message: {exc}"[:200]))
            return
        draft.ignored_instructions = ex.ignored_instructions
        if ex.refers_to_history:
            last = self.history.last_order(draft.customer_id)
            if not last:
                draft.clarifications.append(Clarification(mention="(same as last time)", reason="no previous order found"))
            items = self.search.items
            draft.lines = [OrderLine(**ln, name=items[ln["sku"]].name, mention="same as last time") for ln in last]
        elif not ex.is_order or not ex.mentions:
            draft.clarifications.append(Clarification(mention="(not an order)", reason="no products found; route to a person"))
            return
        for m in ex.mentions:
            line, clar = self.resolver.resolve(m, budget)
            if clar:
                draft.clarifications.append(clar)
            if line:
                draft.lines.append(line)
        draft.confirm_qty = [ln.sku for ln in draft.lines if needs_qty_confirmation(ln)]


def build_search(embedder_kind: str | None = None, dsn: str | None = None) -> CatalogSearch:
    items = load_catalog()
    embedder = get_embedder(embedder_kind)
    dsn = dsn if dsn is not None else os.getenv("DATABASE_URL")
    if dsn:
        index = PgVectorIndex(dsn, dim=embedder.dim)
        index.build(items, embedder)
    else:
        index = InMemoryIndex(items, embedder)
    return CatalogSearch(items, embedder, index)


def build_orderslate(provider: str | None = None, tracer: Tracer | None = None, dsn: str | None = None) -> OrderSlate:
    provider = provider or os.getenv("OS_LLM_PROVIDER", "offline")
    tracer = tracer or Tracer(os.getenv("OS_TRACE_DIR", "data/traces"))
    llm = LLMClient(provider, os.getenv("OS_LLM_MODEL", "gemini-3.5-flash-lite"), tracer=tracer)
    return OrderSlate(build_search(dsn=dsn), llm, tracer=tracer)
