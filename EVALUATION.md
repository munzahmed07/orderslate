# Evaluation

`python -m evals.run` runs two evaluations and writes `evals/reports/<time>/report.md`, `summary.json` and per-message `results.jsonl`.

## 1. Retrieval

50 hand-written queries (`data/retrieval_queries.jsonl`) with the set of acceptable SKUs, including typos ("magi noodles"), Hindi names ("namak") and ambiguous ones.

| Mode | Hit@1 | Recall@5 | MRR |
| --- | --- | --- | --- |
| fuzzy | 0.98 | 1.00 | 0.99 |
| vector (hashing embedder) | 0.98 | 1.00 | 0.99 |
| hybrid (RRF) | 0.98 | 1.00 | 0.99 |

Each mode misses one query, and not the same one: fuzzy and hybrid rank "Vim bar" above "Vim gel" for "vim dishwash liquid"; vector ranks Maggi 280 g above 70 g for "magi noodles". **The query set is too easy to separate the methods.** A harder set (longer catalogue, more near-duplicates) is the obvious next step. Same numbers with the pgvector index.

## 2. End to end

Each message is run through the full pipeline (extract → search → resolve → guards) and compared with its labels. The baseline (`baseline/fuzzy_only.py`) uses the same parser, then takes the fuzzy top-1 product, never asks and has no pack-size logic.

Metrics: exact match (lines, clarification and confirmation all right), line precision and recall (SKU + quantity + unit must all match), wrong-SKU rate, whether it asked when it should (clarification recall), whether its questions were needed (precision), and unnecessary questions.

Run on 29 Dec 2026, `offline` provider, in-memory index:

| Metric | dev: OS | dev: base | test: OS | test: base | adv: OS | adv: base |
| --- | --- | --- | --- | --- | --- | --- |
| Messages | 30 | 30 | 50 | 50 | 10 | 10 |
| Exact match | 100% | 77% | 98% | 78% | 100% | 40% |
| Line precision | 100% | 85% | 100% | 83% | 100% | 86% |
| Line recall | 100% | 91% | 98% | 87% | 100% | 67% |
| Wrong-SKU rate | 0% | 15% | 0% | 12% | 0% | 14% |
| Clarification recall | 100% | 0% | 100% | 0% | 100% | 0% |
| Clarification precision | 100% | n/a | 75% | n/a | 100% | n/a |
| Unnecessary questions | 0% | 0% | 2% | 0% | 0% | 0% |

The single test miss: "red label 250 aur taj mahal 250 dono 1-1 peti" ("1 case each of both"). The parser did not spread "1-1 peti" across both items, so it asked for Red Label's quantity. That is a safe failure (a question, not a wrong order). It is **not fixed**, to keep the test result honest.

## Real model: Gemini 3.5 Flash-Lite

Two runs on 29 Dec 2026, free tier, thinking level `minimal`, hashing embedder, in-memory index. Calls were paced to 12 a minute for the free tier, so the latency numbers (p50 about 11 s per message) are mostly waiting, not model time (single calls took about 1–5 s).

| Metric (test split, 50 messages) | Run 1 | Run 2 (after unit fix) | Offline rules | Fuzzy baseline |
| --- | --- | --- | --- | --- |
| Exact match | 78% | 90% | 98% | 78% |
| Line precision | 100% | 100% | 100% | 83% |
| Line recall | 82% | 92% | 98% | 87% |
| Wrong-SKU rate | 0% | 0% | 0% | 12% |
| Asked when it should | 3/3 | 3/3 | 3/3 | 0/3 |
| Unnecessary questions | 23% | 11% | 2% | 0% |
| Model calls / cost at paid-tier prices | 116 / $0.034 | 116 / $0.034 | — | — |

Reports: [run 1](docs/eval-history/2026-12-29-gemini-run1-before-unit-fix.md), [run 2](docs/eval-history/2026-12-29-gemini-run2-after-unit-fix.md). Dev and adversarial results are in the reports (run 2: dev 90%, adversarial 80% exact, 0% wrong-SKU on both).

**Run 1 failures, by cause** (all splits, 23 messages): 10 were unit errors (the model turned "1 kg" into a 1 g pack and "1 ltr" into 1 ml, because the schema asked it to convert units); 10 were "which size?" questions for names sold in more than one size; 1 read "4 pack" as a size; 2 were extraction slips ("aur" read as a product; Harpic not matched).

**The fix:** the schema now lets the model copy the unit as written (g, kg, ml, l) and a validator converts it; a bare number with no unit is also tried as kg or litres. The offline results did not change.

**Run 2 failures:** 9 of the 10 are "which size?" questions: plain "maggi" (70 g or 280 g), "surf", "vim", "lays", and "tata salt" once. The labels assume the everyday pack; the model asks instead. Whether that is a model error or a labelling choice is debatable, and with a real shop owner the answer is cheap. The tenth is "maggi 4 pack 1 peti", where the model read "4" as a size.

**Not done on purpose:** I did not tell the model that a plain name means the smallest pack, because that would be tuning the prompt to my own labels. A shop's order history is the better signal for this.

## What these numbers do and do not show

- **Offline provider.** Extraction and the plausibility decision were made by rules, not a model. "LLM calls" in the offline report (77 / 116 / 17) count calls answered by the offline stand-in, at $0.
- **Run 2 is not a clean held-out result either.** The unit fix came from reading run 1's failures on all splits, test included. The change is general (unit handling) and was not tuned to particular messages, but the number is still optimistic.
- **Free-tier transients.** Both runs hit a few 429 (rate limit) and 503 (busy) responses (13 in run 2), all retried successfully.
- **The test split is not clean.** While fixing the offline parser I looked at its output on all 90 messages, including test. From that point the rule was: tune only on dev. The test and adversarial numbers are therefore optimistic.
- **Synthetic labels, one author, no independent review.** See data/README.md.
- **Small.** 50 test messages; one message is 2 percentage points.
- What *is* well supported: the baseline comparison. With the same parser, the deterministic resolver and the "ask" rule remove wrong-SKU lines that a top-1 fuzzy match produces (e.g. "iphone 15 2 piece" becoming 15 units of Yippee noodles).

## Re-running with a model

```bash
OS_LLM_PROVIDER=gemini GEMINI_API_KEY=... python -m evals.run --splits test adversarial
```
The report header records the provider, embedder and index used.
