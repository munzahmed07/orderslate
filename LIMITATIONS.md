# Limitations

- **No WhatsApp integration.** Messages come in through an API and a chat page. Connecting the WhatsApp Business Platform (Meta Cloud API or a provider) needs a verified business account and per-conversation fees; I have not done it.
- **Synthetic catalogue and messages**, written by the author with AI assistance; not reviewed by anyone else; test split seen during development. See data/README.md and EVALUATION.md.
- **Offline numbers only** so far. Model accuracy on real Hinglish (and on Telugu or Hindi in Devanagari, which the parser does not handle at all) is unmeasured.
- **Voice notes and images** (photos of handwritten lists, very common) are not handled.
- **Prices, stock and credit limits** are ignored. A real order needs all three.
- **Thresholds are global** (50 cases / 600 units) rather than per customer.
- **No authentication** on the API or chat page.
- **Retrieval eval set is too easy** to show differences between fuzzy, vector and hybrid.

## Where it sits among existing tools

Positioning only; I have not used or measured these.

- **Distributor management and sales-force apps** (for example Bizom and FieldAssist) give salespeople and retailers structured order-taking apps. OrderSlate targets the orders that still arrive as free text.
- **WhatsApp commerce platforms** offer catalogues and order flows inside WhatsApp, where the customer picks from menus. OrderSlate is for the customer who just types.
