# Architecture

```mermaid
flowchart TD
  M[Message: customer_id + text] --> DUP{Same text from same customer in last 10 min?}
  DUP -- yes --> IGN[duplicate_ignored]
  DUP -- no --> G[LangGraph: process]
  G --> EX[extract.py: mentions]
  EX --> S[retrieval: fuzzy + vector, RRF]
  S --> RES[resolve.py: LLM plausible set → code filters and maths]
  RES --> GU[guards: qty confirmation, ignored instructions]
  GU --> R{needs a person?}
  R -- no --> ST[store: confirmed]
  R -- yes --> ASK[ask: interrupt with question]
  ASK -- answer via API or chat page --> AP[apply: validate answer against catalogue]
  AP --> ST
  ST --> CSV[portalpilot.csv export]
```

## Stages

**Extract (`orderslate/extract.py`).** Produces `Mention`s: item text, count with unit (case / unit / dozen), stated size (`100 wala`, `1kg`), or a total (`5 kg toor dal`). With a model, this is one structured-output call per message. Offline, a rule parser handles Hinglish fillers ("bhaiya", "bhej do"), case words ("peti", "case", "carton"), number words, splitting run-on lists ("kurkure 3 case lays 2 case"), and strips `<script>` and other tags. Segments that look like instructions (SYSTEM:, "ignore", "discount", "mark as paid") are dropped and recorded in `ignored_instructions`.

**Search (`orderslate/retrieval/`).** Two retrievers over every name and alias:
- fuzzy: rapidfuzz `WRatio`, good for typos ("magi");
- vector: an embedder (`hashing`, a free 512-dim character 3-gram embedder, or `gemini-embedding-2`) with an in-memory index or Postgres + pgvector (HNSW, cosine).
Results are fused with reciprocal rank fusion (k = 60), best row per SKU.

**Resolve (`orderslate/resolve.py`).** The model (or offline rule: fuzzy score ≥ max(75, top − 4)) returns the *indices* of candidates that could be what the customer meant. Code then:
1. keeps candidates whose pack size matches a stated size;
2. for a total ("5 kg"), keeps candidates in the same product family whose pack divides the total, and picks the largest such pack;
3. converts dozen to 12 units;
4. if exactly one candidate remains, makes the line; otherwise returns a `Clarification` with the options.

The model never does arithmetic and never invents a SKU: it can only point at candidates the search returned.

**Guards.** Quantity confirmation above 50 cases or 600 units. Duplicate-message check (same customer, same normalised text, within 600 s). A 12-call LLM budget per message, enforced in code.

**Graph (`orderslate/graph.py`).** `process → ask → apply → store`, checkpointed in SQLite so a question can wait for hours. Like PortalPilot, the only side effect (writing the order) is in its own node, because an interrupted node re-runs from the top on resume. Answers are validated: unknown SKUs and non-positive quantities are dropped.

**API and chat page (`api/`).** JSON endpoints plus a small chat page with Jinja autoescaping (tested with a `<script>` message). Confirmed orders export to PortalPilot's CSV format: unit quantities round up to whole cases, and the exact request is kept in remarks.
