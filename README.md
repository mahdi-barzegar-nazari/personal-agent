# personal-agent

Personal AI agent with a Telegram interface, running as a webhook on Vercel. Current step: owner-only skeleton (no model yet).

- Only `OWNER_TELEGRAM_ID` gets answers, only in a private chat. Everyone else is ignored silently.
- Entrypoint is `app.py` (plain WSGI app named `app`). Telegram POSTs to `/api/webhook` with a secret header; wrong secret -> 403.
- Handled update ids are stored in Supabase (`sql/001_agent_processed_updates.sql`) so retries never run twice.
- Secrets live in Vercel environment variables only. See `.env.example` for the names.
- `GET /api/webhook` (or any GET) returns which settings are missing (names only, never values).
- Register the webhook: `python scripts/set_webhook.py https://YOUR-PROJECT.vercel.app/api/webhook`
- Tests: `pip install -r requirements-dev.txt && pytest`
- Housekeeping later: the table only grows; delete rows older than a few days from time to time.
