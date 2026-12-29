# Data

All data here is **synthetic**, written for this project. No real shop, customer or supplier data is used.

| File | What | Size |
| --- | --- | --- |
| `catalog.csv` | A small FMCG distributor catalogue: SKU, name, brand, category, pack size and unit, case size, price, and pipe-separated aliases (Hindi/Hinglish names, common misspellings) | 49 SKUs |
| `demo_catalog.csv` | The same 49 products plus 111 more, for the public demo only. No accuracy figure was measured on it. | 160 SKUs |
| `messages.jsonl` | Shop-owner order messages in the style of WhatsApp: Hinglish, typos, "peti" for case, totals like "5 kg", missing sizes | 30 dev, 50 test, 10 adversarial |
| `history.json` | Last order for a few customers, for "same as last time" | 3 customers |
| `retrieval_queries.jsonl` | Search queries with the set of correct SKUs, for the retrieval eval | 50 |

`scripts/build_dataset.py` writes `messages.jsonl` and `history.json` and checks every label against the catalogue (0 unknown SKUs).

## Labels

Each message has `expected.lines` (SKU, quantity, case or unit), `expected.clarify` (the mentions a careful person would ask about, such as "parle g" with no size), and `expected.confirm_qty` (whether the quantity is large enough to double-check: more than 50 cases or 600 units).

## Caveats (read before quoting numbers)

1. **Written by the same author as the system**, with AI assistance. The messages reflect my idea of how shop owners write, not a sample of real messages.
2. **No independent label check yet.** The plan was for two people to review the labels; that has not happened. Some labels involve judgement (is "parle g 2 peti" ambiguous? I labelled it so, because the catalogue has three Parle-G pack sizes).
3. **The test split is not fully held out.** While fixing the offline parser I looked at its output on all 90 messages, test included. See EVALUATION.md.
