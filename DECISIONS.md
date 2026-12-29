# Decisions

**1. The LLM points, code calculates.** The model only returns indices of plausible catalogue candidates; pack-size filtering, total-to-pack conversion and dozen maths are code. *Why:* arithmetic and SKU invention are where LLM order parsers go wrong, and both are cheap to do exactly. *Cost:* a rule set to maintain for units and sizes.

**2. Ask rather than guess.** If more than one product fits after filtering, OrderSlate asks. *Cost:* some extra questions (1 of 47 unnecessary on the test split). *Why:* a wrong SKU means a return trip and a credit note; a question costs the shop owner one tap. The baseline never asks and gets 12% of lines on the wrong SKU on the test split.

**3. Hybrid retrieval with RRF.** Fuzzy matching handles typos; vectors handle word-order and partial names; RRF combines ranks without tuning score scales. *Honest note:* on the current 50-query set all three modes score the same (hit@1 0.98), so the set is too easy to show a difference. The hybrid design is kept because the cost is small and real catalogues are larger and messier.

**4. A free local embedder by default.** Character 3-gram hashing (512 dims) costs nothing and needs no key. `gemini-embedding-2` is one environment variable away (`OS_EMBEDDER=gemini`).

**5. pgvector, but optional.** In-memory index for tests and small catalogues; Postgres + pgvector (HNSW) when `DATABASE_URL` is set. Verified against a real Postgres 16 + pgvector 0.6 locally and in a Docker container.

**6. Totals pick the largest pack that divides the total, within one product family.** "5 kg toor dal" → 5 × 1 kg. "2 kg toor" with 1 kg and 500 g packs → 2 × 1 kg. If no pack divides the total, it asks.

**7. Confirmation thresholds are fixed numbers (50 cases, 600 units).** Simple and explainable; a real deployment would use each customer's order history.

**8. Duplicate guard on normalised text for 10 minutes.** Catches forwarded or re-sent messages. A genuine identical re-order inside 10 minutes would be wrongly ignored; the response says so and keeps the original order id.

**9. Gemini 3.5 Flash-Lite with minimal thinking.** Cheapest current Google model with structured output and a free tier ($0.30 / $2.50 per million tokens paid, checked 29 Dec 2026); `OS_THINKING_LEVEL=minimal` keeps output tokens down.

**10. The model copies units as written; code converts.** The first real-model run asked for units like "1 kg" as 1 g and "1 ltr" as 1 ml, because the schema made the model convert to grams and millilitres. The schema now accepts g, kg, ml and l exactly as written, and a validator converts. This is decision 1 applied to units, found by the eval.

**11. Offline provider.** Same reason as PortalPilot: every test and CI run is free and deterministic. Cost: offline numbers are not model numbers.
