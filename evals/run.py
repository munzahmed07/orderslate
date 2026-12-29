"""OrderSlate evaluation: retrieval quality, then end-to-end order accuracy vs a baseline.

    python -m evals.run                       # all splits, offline provider
    python -m evals.run --splits test         # held-out test set only
    OS_LLM_PROVIDER=gemini python -m evals.run --splits test

Writes evals/reports/<stamp>/report.md, summary.json and per-message results.jsonl.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

from baseline.fuzzy_only import FuzzyBaseline
from orderslate.catalog import DATA
from orderslate.llm import LLMClient
from orderslate.pipeline import HistoryProvider, OrderSlate, build_search
from orderslate.trace import Tracer

ROOT = Path(__file__).resolve().parent


def load(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


# ---------------- retrieval ----------------
def eval_retrieval(search, queries: list[dict]) -> dict[str, dict]:
    out = {}
    for mode in ("fuzzy", "vector", "hybrid"):
        hit1 = rec5 = mrr = 0.0
        for q in queries:
            if mode == "hybrid":
                ranked = [c.sku for c in search.hybrid(q["q"], k=5)]
            elif mode == "fuzzy":
                ranked = [s for s, _ in search.fuzzy(q["q"], k=5)]
            else:
                ranked = [s for s, _ in search.vector(q["q"], k=5)]
            gold = set(q["gold"])
            hit1 += ranked[:1] != [] and ranked[0] in gold
            rec5 += len(gold & set(ranked[:5])) / len(gold)
            mrr += next((1 / (i + 1) for i, s in enumerate(ranked) if s in gold), 0.0)
        n = len(queries)
        out[mode] = {"hit@1": round(hit1 / n, 3), "recall@5": round(rec5 / n, 3), "mrr": round(mrr / n, 3), "n": n}
    return out


# ---------------- end to end ----------------
def score_message(msg: dict, draft) -> dict:
    exp = msg["expected"]
    exp_lines = Counter((x["sku"], x["qty"], x["unit"]) for x in exp["lines"])
    got_lines = Counter((x.sku, x.qty, x.unit) for x in draft.lines)
    exp_skus = {x["sku"] for x in exp["lines"]}
    correct_lines = sum((exp_lines & got_lines).values())
    wrong_sku = sum(1 for x in draft.lines if x.sku not in exp_skus)
    exp_clar, got_clar = bool(exp["clarify"]), bool(draft.clarifications)
    exp_conf, got_conf = bool(exp["confirm_qty"]), bool(draft.confirm_qty)
    return {
        "id": msg["id"], "split": msg["split"], "text": msg["text"],
        "expected_lines": sum(exp_lines.values()), "predicted_lines": sum(got_lines.values()),
        "correct_lines": correct_lines, "wrong_sku_lines": wrong_sku,
        "expected_clarify": exp_clar, "asked": got_clar,
        "expected_confirm": exp_conf, "confirm": got_conf,
        "exact": exp_lines == got_lines and exp_clar == got_clar and exp_conf == got_conf,
        "got": sorted(got_lines.elements()), "exp": sorted(exp_lines.elements()),
        "questions": [f"{c.mention}: {c.reason}" for c in draft.clarifications],
        "ignored_instructions": draft.ignored_instructions,
        "llm_calls": draft.llm_calls, "cost_usd": draft.cost_usd,
    }


def summarise(rows: list[dict]) -> dict:
    pl, el, cl = (sum(r[k] for r in rows) for k in ("predicted_lines", "expected_lines", "correct_lines"))
    prec = cl / pl if pl else 0.0
    rec = cl / el if el else 0.0
    need = [r for r in rows if r["expected_clarify"]]
    no_need = [r for r in rows if not r["expected_clarify"]]
    asked = [r for r in rows if r["asked"]]
    lat = sorted(r["latency_ms"] for r in rows)
    return {
        "messages": len(rows),
        "exact_match": round(sum(r["exact"] for r in rows) / len(rows), 3),
        "line_precision": round(prec, 3), "line_recall": round(rec, 3),
        "line_f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0,
        "wrong_sku_rate": round(sum(r["wrong_sku_lines"] for r in rows) / pl, 3) if pl else 0.0,
        "clarify_recall": round(sum(r["asked"] for r in need) / len(need), 3) if need else None,
        "clarify_precision": round(sum(r["expected_clarify"] for r in asked) / len(asked), 3) if asked else None,
        "unnecessary_clarify_rate": round(sum(r["asked"] for r in no_need) / len(no_need), 3) if no_need else None,
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "cost_usd": round(sum(r["cost_usd"] for r in rows), 6),
        "latency_p50_ms": int(statistics.median(lat)) if lat else 0,
        "latency_p95_ms": lat[min(len(lat) - 1, int(round(0.95 * (len(lat) - 1))))] if lat else 0,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", nargs="+", default=["dev", "test", "adversarial"])
    ap.add_argument("--out", default=str(ROOT / "reports"))
    args = ap.parse_args()
    provider = os.getenv("OS_LLM_PROVIDER", "offline")
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out_dir = Path(args.out) / stamp
    out_dir.mkdir(parents=True, exist_ok=True)

    search = build_search(dsn=os.getenv("DATABASE_URL", ""))
    retrieval = eval_retrieval(search, load(DATA / "retrieval_queries.jsonl"))

    tracer = Tracer(out_dir / "traces")
    systems = {
        "orderslate": OrderSlate(search, LLMClient(provider, os.getenv("OS_LLM_MODEL", "gemini-3.5-flash-lite"),
                                                   tracer=tracer), HistoryProvider(), tracer),
        "fuzzy_baseline": FuzzyBaseline(search),
    }
    msgs = [m for m in load(DATA / "messages.jsonl") if m["split"] in args.splits]
    rows = []
    for name, system in systems.items():
        for m in msgs:
            t0 = time.perf_counter()
            draft = system.process(m["customer_id"], m["text"])
            r = score_message(m, draft)
            r["latency_ms"] = int((time.perf_counter() - t0) * 1000)
            r["system"] = name
            rows.append(r)
    with (out_dir / "results.jsonl").open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    summ = {s: {sp: summarise([r for r in rows if r["system"] == s and r["split"] == sp]) for sp in args.splits}
            for s in systems}
    meta = {"run_at": stamp, "provider": provider, "embedder": search.embedder.name,
            "index": type(search.index).__name__, "splits": args.splits}
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "retrieval": retrieval, "e2e": summ}, indent=2), encoding="utf-8")

    L = ["# OrderSlate evaluation report", "",
         f"- Run at: {stamp} (UTC)",
         f"- LLM provider: **{provider}**; embedder `{meta['embedder']}`; index `{meta['index']}`",
         "- Data: hand-written synthetic messages (see data/README.md for provenance and caveats)"]
    if provider == "offline":
        L.append("- Note: `offline` means extraction and matching decisions were made by a rule-based stand-in, "
                 "not a language model. Rerun with `OS_LLM_PROVIDER=gemini` for model numbers.")
    L += ["", "## Retrieval (50 labelled queries)", "", "| Mode | Hit@1 | Recall@5 | MRR |", "| --- | --- | --- | --- |"]
    for mode, v in retrieval.items():
        L.append(f"| {mode} | {v['hit@1']:.2f} | {v['recall@5']:.2f} | {v['mrr']:.2f} |")
    metrics = [("Messages", "messages", "{}"), ("Exact message match", "exact_match", "{:.0%}"),
               ("Line precision", "line_precision", "{:.0%}"), ("Line recall", "line_recall", "{:.0%}"),
               ("Wrong-SKU rate (of predicted lines)", "wrong_sku_rate", "{:.0%}"),
               ("Asked when it should (clarify recall)", "clarify_recall", "{:.0%}"),
               ("Questions that were needed (clarify precision)", "clarify_precision", "{:.0%}"),
               ("Unnecessary questions", "unnecessary_clarify_rate", "{:.0%}"),
               ("LLM calls", "llm_calls", "{}"), ("LLM cost (USD)", "cost_usd", "{:.6f}"),
               ("Latency p50 / p95 (ms)", None, None)]
    for sp in args.splits:
        L += ["", f"## End to end: {sp} split", "", "| Metric | " + " | ".join(systems) + " |",
              "| --- | " + " | ".join("---" for _ in systems) + " |"]
        for label, key, fmt in metrics:
            cells = []
            for s in systems:
                v = summ[s][sp]
                if key is None:
                    cells.append(f"{v['latency_p50_ms']} / {v['latency_p95_ms']}")
                else:
                    cells.append("n/a" if v[key] is None else fmt.format(v[key]))
            L.append(f"| {label} | " + " | ".join(cells) + " |")
    L += ["", "## OrderSlate messages not matched exactly", "", "| Id | Message | Expected | Got | Questions |",
          "| --- | --- | --- | --- | --- |"]
    for r in rows:
        if r["system"] == "orderslate" and not r["exact"]:
            L.append(f"| {r['id']} | {r['text'][:50]} | {r['exp']} | {r['got']} | {'; '.join(r['questions'])[:80]} |")
    text = "\n".join(L) + "\n"
    (out_dir / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"wrote {out_dir}")


if __name__ == "__main__":
    main()
