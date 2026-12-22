# personal-agent

Personal AI assistant with a Telegram interface, running as a webhook on Vercel. Current step: chat with a Groq model,
memory in Supabase, no tools yet (the model cannot run or read anything; its system prompt says so).

- Only `OWNER_TELEGRAM_ID` gets answers, only in a private chat. Everyone else is ignored silently.
- Entrypoint is `app.py` (plain WSGI app named `app`). Telegram POSTs to `/api/webhook` with a secret header; wrong secret -> 403.
- Flow: owner check -> dedupe update id (Supabase) -> daily counter -> last N messages from Supabase -> Groq (keys rotate on
  429/401/5xx/timeout) -> save the exchange -> reply.
- Limits are soft for the owner: `DAILY_WARN` (default 400) only appends a warning line; `DAILY_LIMIT` (default 2000) is a
  runaway safety net. If the counter is unavailable the chat keeps working.
- `/agent <goal>`: a read-only agent loop (tools: `list_files`, `read_file` on the repos in `GITHUB_REPOS`). Hard limits in code:
  max steps, 3 tool calls per step, a time budget, a cap on tool output. The reply ends with a report built by the code
  (what really ran, what failed, whether a limit was hit). File contents are treated as data, secrets-looking files are
  never read, and key patterns are redacted from what the model sees.
- `/duo <goal>`: a coder agent and a critic agent (different models) take turns, up to `DUO_MAX_ROUNDS`, with a time limit.
  The critic must open with `VERDICT: APPROVE|REVISE` and justify it; an approval without evidence is flagged. Both can use the
  read-only repo tools when a repo is configured. Nothing is written anywhere. `/rtl <text>` echoes text with RTL marks.
- Commands: `/ping`, `/status` (models, keys, today's usage), `/models` (what Groq offers your keys right now),
  `/reset` (clear memory), `/help`.
- Models are tried in order (`GROQ_MODEL`, comma-separated). Groq retires models regularly (llama-3.3-70b-versatile went on
  2026-08-16), so use `/models` when the bot reports a model problem.
- Secrets live in Vercel environment variables only. See `.env.example` for the names.
- `GET /api/webhook` returns which settings are missing (names only, never values).
- SQL to run once in Supabase, in order: `sql/001_agent_processed_updates.sql`, `sql/002_agent_memory_and_usage.sql`.
- Register the webhook: `python scripts/set_webhook.py https://YOUR-PROJECT.vercel.app/api/webhook`
- Tests: `pip install -r requirements-dev.txt && pytest`
- Housekeeping later: `agent_processed_updates` and `agent_messages` only grow; delete old rows from time to time.
- Free-tier limits change. Groq's published limits are per model and per organization, so extra keys from the same
  account do not add quota. Groq itself enforces the real limit; the bot reports it honestly when it hits.

## Telegram formatting
Replies pass through `services/telegram_format.py`: tables become bullet lines, `**bold**`/`code` become Telegram HTML
(plain-text retry if Telegram rejects it), every line starts with an invisible right-to-left mark so lines that begin with
an English word are not laid out left-to-right, and long replies are split into several messages.
