# personal-agent

Personal AI agent with a Telegram interface. Step 1: an owner-only skeleton (no model yet).

- Only `OWNER_TELEGRAM_ID` gets answers, only in a private chat. Everyone else is ignored silently.
- Secrets live in environment variables (Render dashboard), never in the repo.
- Run tests: `pip install -r requirements-dev.txt && pytest`
- Run locally: copy `.env.example` to `.env`, export the variables, `pip install -r requirements.txt`, `python main.py`.
  Do not run it locally while the Render service uses the same bot token (two pollers conflict).
