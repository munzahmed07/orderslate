"""Order storage (SQLite) with a duplicate-message guard.

Customers often resend the same WhatsApp message when they don't get a quick reply.
The same customer sending the same normalised text within DUPLICATE_WINDOW_S is treated
as a resend: we return the original order instead of creating a second one.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from orderslate.models import OrderDraft, OrderLine

DUPLICATE_WINDOW_S = 600

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL,
    text TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    status TEXT NOT NULL,       -- needs_clarification | confirmed | cancelled
    draft TEXT NOT NULL,
    lines TEXT NOT NULL DEFAULT '[]',
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_dedupe ON orders(customer_id, text_hash, created_at);
"""


def text_hash(customer_id: str, text: str) -> str:
    norm = re.sub(r"\s+", " ", text.lower()).strip()
    return hashlib.sha256(f"{customer_id}|{norm}".encode()).hexdigest()[:16]


class OrderStore:
    def __init__(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def find_recent_duplicate(self, customer_id: str, text: str, now: float | None = None) -> str | None:
        now = now or time.time()
        with self._conn() as c:
            row = c.execute(
                "SELECT order_id FROM orders WHERE customer_id = ? AND text_hash = ? AND created_at >= ? "
                "ORDER BY created_at DESC LIMIT 1",
                (customer_id, text_hash(customer_id, text), now - DUPLICATE_WINDOW_S),
            ).fetchone()
        return row["order_id"] if row else None

    def create(self, draft: OrderDraft, status: str, now: float | None = None) -> str:
        oid = "O-" + uuid.uuid4().hex[:8]
        with self._conn() as c:
            c.execute(
                "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (oid, draft.customer_id, draft.text, text_hash(draft.customer_id, draft.text), status,
                 draft.model_dump_json(), json.dumps([ln.model_dump() for ln in draft.lines]), now or time.time()),
            )
        return oid

    def update(self, order_id: str, status: str, lines: list[OrderLine], draft: OrderDraft | None = None) -> None:
        with self._conn() as c:
            c.execute("UPDATE orders SET status = ?, lines = ?, draft = COALESCE(?, draft) WHERE order_id = ?",
                      (status, json.dumps([ln.model_dump() for ln in lines]),
                       draft.model_dump_json() if draft else None, order_id))

    def get(self, order_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["draft"] = OrderDraft.model_validate_json(d["draft"])
        d["lines"] = [OrderLine(**x) for x in json.loads(d["lines"])]
        return d

    def recent(self, limit: int = 20) -> list[dict]:
        with self._conn() as c:
            rows = c.execute("SELECT order_id FROM orders ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
        return [self.get(r["order_id"]) for r in rows]
