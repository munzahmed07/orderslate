"""Public demo page: type an order, see the matched lines, answer a question if one is asked.

It runs the same extract -> search -> resolve code and the same answer handling as the main app, but
stores nothing: no database, no shared inbox, so visitors never see each other's messages. The browser
holds the half-finished order between the two requests and the server re-validates it.

    GET  /             the page
    POST /demo/order   {text} -> lines, questions, and how the message was read
    POST /demo/answer  {lines, confirm_qty, add_lines, keep_large} -> final order and its CSV

Run: uvicorn api.demo:app --port 8300      Hosting and limits: docs/live-demo.md
"""

from __future__ import annotations

import os
import re
import secrets
from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from api.main import next_weekday, to_portalpilot_csv
from orderslate.catalog import DATA, load_catalog
from orderslate.graph import apply_answer
from orderslate.llm import LLMClient
from orderslate.models import Clarification, OrderDraft, OrderLine
from orderslate.pipeline import HistoryProvider, OrderSlate
from orderslate.public_llm import CircuitBreaker, GuardedLLM, ModelUnavailable, Window
from orderslate.retrieval.embed import HashingEmbedder
from orderslate.retrieval.index import InMemoryIndex
from orderslate.retrieval.search import CatalogSearch
from orderslate.trace import Tracer

TEMPLATES = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
CUSTOMER = "K006"  # the sample customer with a previous order, so "same as last time" works

# Gemini's terms allow only paid keys for apps offered to users in the EEA, Switzerland and the UK.
# The demo uses a free key, so visitors from these countries get the offline rules instead.
FREE_KEY_EXCLUDED = set(
    "AT BE BG HR CY CZ DK EE FI FR DE GR HU IE IT LV LT LU MT NL PL PT RO SK SI ES SE IS LI NO CH GB".split()
)


class SilentTracer(Tracer):
    """Keeps nothing: visitor messages are not logged."""

    def __init__(self) -> None:
        super().__init__(None)

    def event(self, kind: str, **fields) -> None:
        return


class OrderIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)


class LineIn(BaseModel):
    sku: str = Field(max_length=20)
    qty: int = Field(ge=1, le=100_000)
    unit: Literal["case", "unit"]


class FinishIn(BaseModel):
    lines: list[LineIn] = Field(default_factory=list, max_length=40)
    confirm_qty: list[str] = Field(default_factory=list, max_length=40)
    add_lines: list[LineIn] = Field(default_factory=list, max_length=40)
    keep_large: bool = True


def create_demo(models: list[LLMClient] | None = None, daily_calls: int | None = None, ai_per_visitor: int = 10,
                requests_per_visitor: int = 60) -> FastAPI:
    # A bigger shop than data/catalog.csv, which stays as it is because the evaluation is measured on it.
    products, embedder = load_catalog(str(DATA / "demo_catalog.csv")), HashingEmbedder()
    search = CatalogSearch(products, embedder, InMemoryIndex(products, embedder))
    items = search.items
    rules = LLMClient("offline", tracer=SilentTracer())
    if models is None and os.getenv("GEMINI_API_KEY") and os.getenv("OS_LLM_PROVIDER") != "offline":
        names = [os.getenv("OS_LLM_MODEL", "gemini-3.5-flash-lite"),
                 os.getenv("DEMO_BACKUP_MODEL", "gemini-3.1-flash-lite")]
        models = [LLMClient("gemini", n, timeout_s=10, max_retries=0, tracer=SilentTracer(), pace=False)
                  for n in dict.fromkeys(names) if n]
    models = models or []
    # A free key allows about 500 calls a day per model; a typical order uses 2 to 4.
    calls = Window(daily_calls or int(os.getenv("DEMO_DAILY_CALLS", "400")), 86_400)
    ai_visits, visits = Window(ai_per_visitor, 600), Window(requests_per_visitor, 600)
    breaker = CircuitBreaker()
    app = FastAPI(title="OrderSlate demo", docs_url=None, redoc_url=None, openapi_url=None)

    def visitor(request: Request) -> str:
        # Vercel overwrites x-real-ip, so a visitor cannot fake it there.
        return request.headers.get("x-real-ip") or (request.client.host if request.client else "?")

    def rate_limit(request: Request) -> None:
        if not visits.take(visitor(request)):
            raise HTTPException(429, "That's a lot of orders! Please wait a few minutes and try again.")

    def why_rules(request: Request) -> str | None:
        """None if this message may use the model, otherwise the reason it can't."""
        if not models:
            return "The AI model is switched off on this copy of the demo."
        country = request.headers.get("x-vercel-ip-country", "").upper()
        if country in FREE_KEY_EXCLUDED or (not country and os.getenv("VERCEL")):
            return "Google's free Gemini tier can't be offered in your region."
        if breaker.open:
            return "The AI model is busy right now."
        if not ai_visits.take(visitor(request)):
            return "You've used your AI orders for the next few minutes."
        return None

    def asked_for(mention: str, llm: GuardedLLM) -> dict:
        """The quantity already in the message, so the question doesn't make the visitor retype it."""
        found = next((s["output"]["mentions"] for s in llm.steps if s["task"] == "extract_order"), [])
        for m in found:
            n = m.get("count", 0) * (12 if m.get("count_unit") == "dozen" else 1)
            if m["item_text"].strip() == mention and n >= 1 and float(n).is_integer():
                return {"qty": int(n), "unit": "case" if m.get("count_unit") == "case" else "unit"}
        return {"qty": 1, "unit": "case"}

    def worth_offering(c: Clarification) -> list[str]:
        """For a product the shop doesn't stock, the nearest search hits can be silly (dog food -> milk),
        so offer only those that share a word with what was asked for."""
        words = {w for w in re.findall(r"[a-z]+", c.mention.lower()) if len(w) > 3}
        return [s for s in c.options if s in items and (
            c.reason != "product not found in catalogue"
            or words & set(re.findall(r"[a-z]+", " ".join(items[s].search_texts()))))]

    def run(text: str, llm: GuardedLLM) -> OrderDraft:
        return OrderSlate(search, llm, HistoryProvider(), SilentTracer()).process(CUSTOMER, text)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/", response_class=HTMLResponse)
    def page(request: Request):
        nonce = secrets.token_urlsafe(16)
        resp = TEMPLATES.TemplateResponse(request, "demo.html", {
            "nonce": nonce, "ai": bool(models), "catalogue": list(items.values())})
        resp.headers["Content-Security-Policy"] = (
            f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'; "
            "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        return resp

    @app.post("/demo/order")
    def order(body: OrderIn, request: Request):
        rate_limit(request)
        if not body.text.strip():
            raise HTTPException(422, "Type an order first.")
        note = why_rules(request)
        engine = "rules"
        llm = GuardedLLM([rules])
        if note is None:
            llm = GuardedLLM(models, calls, breaker)
            try:
                draft = run(body.text, llm)
                engine = "gemini"
            except ModelUnavailable:
                note, llm = "The AI model is busy or has reached its daily limit.", GuardedLLM([rules])
        if engine == "rules":
            draft = run(body.text, llm)
        return {
            "engine": engine, "model": " and ".join(llm.used) if engine == "gemini" else None, "note": note,
            "lines": [ln.model_dump() for ln in draft.lines],
            "questions": [{"mention": c.mention, "reason": c.reason, **asked_for(c.mention, llm),
                           "options": [{"sku": s, "name": items[s].name} for s in worth_offering(c)]}
                          for c in draft.clarifications],
            "confirm_qty": [{"sku": s, "name": items[s].name} for s in draft.confirm_qty],
            "ignored_instructions": draft.ignored_instructions,
            "steps": llm.steps,
        }

    @app.post("/demo/answer")
    def answer(body: FinishIn, request: Request):
        rate_limit(request)
        if any(ln.sku not in items for ln in body.lines + body.add_lines):
            raise HTTPException(422, "Unknown product.")
        lines = [OrderLine(**ln.model_dump(), name=items[ln.sku].name) for ln in body.lines]
        lines = apply_answer(lines, body.confirm_qty, {
            "confirm_qty": body.keep_large, "add_lines": [ln.model_dump() for ln in body.add_lines]}, items)
        order = {"order_id": "DEMO", "customer_id": CUSTOMER, "lines": lines}
        return {"status": "confirmed" if lines else "empty", "lines": [ln.model_dump() for ln in lines],
                "csv": to_portalpilot_csv(order, items, next_weekday(date.today())) if lines else ""}

    return app


app = create_demo()
