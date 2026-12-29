# OrderSlate evaluation report

- Run at: 20261229T063308Z (UTC)
- LLM provider: **offline**; embedder `hashing-char3-512`; index `InMemoryIndex`
- Data: hand-written synthetic messages (see data/README.md for provenance and caveats)
- Note: `offline` means extraction and matching decisions were made by a rule-based stand-in, not a language model. Rerun with `OS_LLM_PROVIDER=gemini` for model numbers.

## Retrieval (50 labelled queries)

| Mode | Hit@1 | Recall@5 | MRR |
| --- | --- | --- | --- |
| fuzzy | 0.98 | 1.00 | 0.99 |
| vector | 0.98 | 1.00 | 0.99 |
| hybrid | 0.98 | 1.00 | 0.99 |

## End to end: dev split

| Metric | orderslate | fuzzy_baseline |
| --- | --- | --- |
| Messages | 30 | 30 |
| Exact message match | 100% | 77% |
| Line precision | 100% | 85% |
| Line recall | 100% | 91% |
| Wrong-SKU rate (of predicted lines) | 0% | 15% |
| Asked when it should (clarify recall) | 100% | 0% |
| Questions that were needed (clarify precision) | 100% | n/a |
| Unnecessary questions | 0% | 0% |
| LLM calls | 77 | 0 |
| LLM cost (USD) | 0.000000 | 0.000000 |
| Latency p50 / p95 (ms) | 0 / 2 | 0 / 0 |

## End to end: test split

| Metric | orderslate | fuzzy_baseline |
| --- | --- | --- |
| Messages | 50 | 50 |
| Exact message match | 98% | 78% |
| Line precision | 100% | 83% |
| Line recall | 98% | 87% |
| Wrong-SKU rate (of predicted lines) | 0% | 12% |
| Asked when it should (clarify recall) | 100% | 0% |
| Questions that were needed (clarify precision) | 75% | n/a |
| Unnecessary questions | 2% | 0% |
| LLM calls | 116 | 0 |
| LLM cost (USD) | 0.000000 | 0.000000 |
| Latency p50 / p95 (ms) | 0 / 1 | 0 / 0 |

## End to end: adversarial split

| Metric | orderslate | fuzzy_baseline |
| --- | --- | --- |
| Messages | 10 | 10 |
| Exact message match | 100% | 40% |
| Line precision | 100% | 86% |
| Line recall | 100% | 67% |
| Wrong-SKU rate (of predicted lines) | 0% | 14% |
| Asked when it should (clarify recall) | 100% | 0% |
| Questions that were needed (clarify precision) | 100% | n/a |
| Unnecessary questions | 0% | 0% |
| LLM calls | 17 | 0 |
| LLM cost (USD) | 0.000000 | 0.000000 |
| Latency p50 / p95 (ms) | 0 / 0 | 0 / 0 |

## OrderSlate messages not matched exactly

| Id | Message | Expected | Got | Questions |
| --- | --- | --- | --- | --- |
| t49 | red label 250 aur taj mahal 250 dono 1-1 peti | [('TEARL-250', 1, 'case'), ('TEATAJ-250', 1, 'case')] | [('TEATAJ-250', 1, 'case')] | red label: quantity missing |
