# Live demo

Live at https://orderslate.vercel.app

`api/demo.py` is a public, single-page version of OrderSlate. It uses the same extraction, search, resolving and answer handling as the main app, and stores nothing. The main app's chat page is a shared inbox with no login, so it should not be put on the public internet.

Run it locally: `uvicorn api.demo:app --port 8300`

The demo shop has 160 products (`data/demo_catalog.csv`). The accuracy figures in EVALUATION.md were measured on the 49-product `data/catalog.csv`, not on this one.

## Hosting

Vercel's free Hobby plan (checked 29 December 2026). Render's free plan sleeps after 15 minutes and takes about a minute to wake, which is too slow for a link on a resume. The settings are already in the repository: `vercel.json`, `.python-version`, and `[tool.vercel]` in `pyproject.toml`. Vercel redeploys on every push to `main`.

| Setting (all optional) | Effect |
| --- | --- |
| `GEMINI_API_KEY` | Turns the AI model on. Without it, the page runs on the offline rules and says so. |
| `OS_LLM_PROVIDER=offline` | Turns the AI model off without deleting the key. |
| `DEMO_BACKUP_MODEL` | Model to use when the main one fails (default `gemini-3.1-flash-lite`; empty for none). |
| `DEMO_DAILY_CALLS` | Model calls allowed per server process per day (default 400). |

## Protecting the key

- The key stays on the server. It is never in the page, a response or the repository.
- **Hard stop:** use a key from its own Google project with no billing attached. The worst a stranger can do is use up that project's free calls for the day.
- **Slowing abuse:** 10 AI orders and 60 requests per visitor per 10 minutes, 300 characters per message, 12 model calls per message, and the daily cap above. These counters are in memory, so they are per process and reset when the host restarts it.
- Google's free models are often overloaded for a moment (HTTP 503). If the first one fails or takes longer than 2.5 seconds, a second free model (`gemini-3.1-flash-lite`) is asked too and the first answer wins. Each gets two tries. If none answers, or the limit is reached, the message is read by the rules instead, and the page says so.
- Google's terms allow only paid keys for apps offered in the EEA, Switzerland and the UK, so visitors there get the rules.
- On the free tier Google may review messages and use them to improve its products. The page tells visitors not to type personal details.
