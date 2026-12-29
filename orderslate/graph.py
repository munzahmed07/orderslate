"""LangGraph flow for one message: process -> (ask a person if needed) -> store.

process      extract + resolve + guards (no side effects)
ask          interrupt(): show clarifications / quantity confirmations to the shop owner
apply        merge the answers into the order lines (validated against the catalogue)
store        write the confirmed order (the only side effect, in its own node)

Duplicate resends are caught before the graph starts (see api.main).
"""

from __future__ import annotations

import sqlite3
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from orderslate.models import OrderDraft, OrderLine
from orderslate.pipeline import OrderSlate
from orderslate.store import OrderStore


class MsgState(TypedDict, total=False):
    order_id: str
    customer_id: str
    text: str
    draft: dict[str, Any]
    lines: list[dict[str, Any]]
    answer: dict[str, Any]
    status: str


def question_text(draft: OrderDraft, items: dict) -> str:
    parts = []
    for c in draft.clarifications:
        if c.mention == "(not an order)":
            parts.append("I couldn't find any products in this message. What would you like to order?")
            continue
        opts = "; ".join(f"{i + 1}) {items[s].name}" for i, s in enumerate(c.options) if s in items)
        parts.append(f"For '{c.mention}' ({c.reason}): {opts or 'please describe the product'}?")
    for sku in draft.confirm_qty:
        ln = next(x for x in draft.lines if x.sku == sku)
        parts.append(f"Please confirm the quantity: {ln.qty} {ln.unit}(s) of {items[sku].name}.")
    return " ".join(parts)


def apply_answer(lines: list[OrderLine], confirm: list[str], ans: dict[str, Any], items: dict) -> list[OrderLine]:
    """Merge a person's answer into the order lines. Answers are validated like any other input."""
    if ans.get("confirm_qty") is False:
        lines = [ln for ln in lines if ln.sku not in confirm]
    out = list(lines)
    for extra in ans.get("add_lines", []):
        sku, qty = extra.get("sku"), int(extra.get("qty", 0))
        if sku not in items or qty <= 0:
            continue
        out.append(OrderLine(sku=sku, qty=qty, unit="case" if extra.get("unit") == "case" else "unit",
                             name=items[sku].name, mention="clarified"))
    return out


def build_graph(slate: OrderSlate, store: OrderStore, checkpointer):
    items = slate.search.items

    def process(state: MsgState) -> MsgState:
        draft = slate.process(state["customer_id"], state["text"])
        return {"draft": draft.model_dump(), "lines": [ln.model_dump() for ln in draft.lines]}

    def route(state: MsgState) -> str:
        d = OrderDraft.model_validate(state["draft"])
        return "ask" if d.needs_human else "store"

    def ask(state: MsgState) -> MsgState:
        d = OrderDraft.model_validate(state["draft"])
        store.update(state["order_id"], "needs_clarification", d.lines, draft=d)
        answer = interrupt({"order_id": state["order_id"], "question": question_text(d, items),
                            "clarifications": [c.model_dump() for c in d.clarifications],
                            "confirm_qty": d.confirm_qty})
        return {"answer": answer}

    def apply(state: MsgState) -> MsgState:
        ans = state.get("answer") or {}
        if ans.get("cancel"):
            return {"status": "cancelled", "lines": []}
        confirm = OrderDraft.model_validate(state["draft"]).confirm_qty
        lines = apply_answer([OrderLine(**x) for x in state["lines"]], confirm, ans, items)
        return {"lines": [ln.model_dump() for ln in lines]}

    def store_node(state: MsgState) -> MsgState:
        status = state.get("status") or ("confirmed" if state.get("lines") else "cancelled")
        store.update(state["order_id"], status, [OrderLine(**x) for x in state.get("lines", [])],
                     draft=OrderDraft.model_validate(state["draft"]))
        if status == "confirmed":
            slate.history.record(state["customer_id"], [OrderLine(**x) for x in state["lines"]])
        return {"status": status}

    g = StateGraph(MsgState)
    g.add_node("process", process)
    g.add_node("ask", ask)
    g.add_node("apply", apply)
    g.add_node("store", store_node)
    g.add_edge(START, "process")
    g.add_conditional_edges("process", route, {"ask": "ask", "store": "store"})
    g.add_edge("ask", "apply")
    g.add_edge("apply", "store")
    g.add_edge("store", END)
    return g.compile(checkpointer=checkpointer)


class SlateGraph:
    def __init__(self, slate: OrderSlate, store: OrderStore, checkpoint_db: str) -> None:
        self._conn = sqlite3.connect(checkpoint_db, check_same_thread=False)
        self.graph = build_graph(slate, store, SqliteSaver(self._conn))

    def start(self, order_id: str, customer_id: str, text: str) -> dict:
        cfg = {"configurable": {"thread_id": order_id}}
        out = self.graph.invoke({"order_id": order_id, "customer_id": customer_id, "text": text}, cfg)
        if out.get("__interrupt__"):
            return {"status": "needs_clarification", **out["__interrupt__"][0].value}
        return {"status": out["status"], "order_id": order_id}

    def answer(self, order_id: str, answer: dict) -> dict:
        out = self.graph.invoke(Command(resume=answer), {"configurable": {"thread_id": order_id}})
        return {"status": out["status"], "order_id": order_id}

    def pending(self, order_id: str) -> bool:
        snap = self.graph.get_state({"configurable": {"thread_id": order_id}})
        return bool(snap.next) and "ask" in snap.next
