"""OrderSlate API and a simulated chat page (stands in for WhatsApp, which needs Business API approval).

    POST /messages                  {customer_id, text} -> confirmed order, or a question for a person
    POST /orders/{id}/answer        resolve the question (pick SKUs, confirm quantities, or cancel)
    GET  /orders/{id}               order JSON
    GET  /orders/{id}/portalpilot.csv   confirmed order as a PortalPilot batch (the joined pipeline)
    GET  /                          chat page

Run: uvicorn api.main:create_app --factory --port 8200
"""

from __future__ import annotations

import csv
import io
import math
import os
from datetime import date, timedelta
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from orderslate.graph import SlateGraph
from orderslate.models import OrderDraft
from orderslate.pipeline import OrderSlate, build_orderslate
from orderslate.store import OrderStore

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))


class MessageIn(BaseModel):
    customer_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,20}$")
    text: str = Field(min_length=1, max_length=1000)


class AnswerIn(BaseModel):
    add_lines: list[dict] = Field(default_factory=list)
    confirm_qty: bool | None = None
    cancel: bool = False


def next_weekday(d: date) -> date:
    d += timedelta(days=1)
    while d.weekday() >= 5:
        d += timedelta(days=1)
    return d


def to_portalpilot_csv(order: dict, items: dict, delivery: date) -> str:
    """Supplier portals order in cases; loose units are rounded up to whole cases and the
    exact request is kept in remarks so nothing is silently lost."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["source_id", "sku", "qty", "delivery_date", "remarks"])
    for n, ln in enumerate(order["lines"], start=1):
        item = items[ln.sku]
        cases = ln.qty if ln.unit == "case" else math.ceil(ln.qty / item.case_size)
        remark = f"{order['customer_id']}: {ln.qty} {ln.unit}(s) requested"
        w.writerow([f"{order['order_id']}-{n}", ln.sku, cases, delivery.isoformat(), remark])
    return buf.getvalue()


def create_app(slate: OrderSlate | None = None, data_dir: str | None = None) -> FastAPI:
    data_dir = data_dir or os.getenv("OS_DATA_DIR", "data")
    Path(data_dir).mkdir(parents=True, exist_ok=True)
    slate = slate or build_orderslate()
    store = OrderStore(Path(data_dir) / "orders.db")
    graph = SlateGraph(slate, store, str(Path(data_dir) / "checkpoints.db"))
    items = slate.search.items
    app = FastAPI(title="OrderSlate")
    app.state.store, app.state.graph = store, graph

    def handle(msg: MessageIn) -> dict:
        dup = store.find_recent_duplicate(msg.customer_id, msg.text)
        if dup:
            return {"order_id": dup, "status": "duplicate_ignored",
                    "note": "same message from this customer in the last 10 minutes; original order kept"}
        oid = store.create(OrderDraft(customer_id=msg.customer_id, text=msg.text), "processing")
        return graph.start(oid, msg.customer_id, msg.text)

    @app.post("/messages")
    def post_message(msg: MessageIn):
        return handle(msg)

    @app.post("/orders/{order_id}/answer")
    def answer(order_id: str, ans: AnswerIn):
        if not graph.pending(order_id):
            raise HTTPException(409, "order is not waiting for an answer")
        return graph.answer(order_id, ans.model_dump())

    @app.get("/orders/{order_id}")
    def get_order(order_id: str):
        o = store.get(order_id)
        if not o:
            raise HTTPException(404, "unknown order")
        return {"order_id": o["order_id"], "customer_id": o["customer_id"], "status": o["status"],
                "text": o["text"], "lines": [ln.model_dump() for ln in o["lines"]],
                "clarifications": [c.model_dump() for c in o["draft"].clarifications],
                "ignored_instructions": o["draft"].ignored_instructions}

    @app.get("/orders/{order_id}/portalpilot.csv", response_class=PlainTextResponse)
    def export(order_id: str, delivery_date: str | None = None):
        o = store.get(order_id)
        if not o or o["status"] != "confirmed":
            raise HTTPException(409, "only confirmed orders can be exported")
        d = date.fromisoformat(delivery_date) if delivery_date else next_weekday(date.today())
        return to_portalpilot_csv(o, items, d)

    # ---------------- chat page ----------------
    @app.get("/", response_class=HTMLResponse)
    def chat(request: Request):
        return TEMPLATES.TemplateResponse(request, "chat.html", {"orders": store.recent(15), "items": items,
                                                                 "pending": {o["order_id"] for o in store.recent(15)
                                                                             if graph.pending(o["order_id"])}})

    @app.post("/chat")
    def chat_post(customer_id: str = Form(...), text: str = Form(...)):
        handle(MessageIn(customer_id=customer_id, text=text))
        return RedirectResponse("/", status_code=303)

    @app.post("/chat/{order_id}/answer")
    async def chat_answer(order_id: str, request: Request):
        if not graph.pending(order_id):
            raise HTTPException(409, "order is not waiting for an answer")
        form = await request.form()
        action = form.get("action", "confirm")
        if action == "cancel":
            graph.answer(order_id, {"cancel": True})
            return RedirectResponse("/", status_code=303)
        add = []
        i = 0
        while f"sku_{i}" in form:  # one answer row per clarification, all submitted together
            sku, qty = form.get(f"sku_{i}", ""), int(form.get(f"qty_{i}") or 0)
            if sku and qty > 0:
                add.append({"sku": sku, "qty": qty, "unit": form.get(f"unit_{i}", "case")})
            i += 1
        graph.answer(order_id, {"add_lines": add, "confirm_qty": form.get("keep_large") != "no"})
        return RedirectResponse("/", status_code=303)

    return app
