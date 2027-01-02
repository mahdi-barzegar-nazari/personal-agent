# personal-agent

A personal assistant for **one owner**, on Telegram and (optionally) Bale. It keeps track of tasks, exams and
reminders, follows topics you care about and answers questions about current events with sources. Python 3.12
standard library only, running as a webhook on Vercel with Supabase for storage and Groq for the language model.

## What it does

- **Tasks and reminders in plain language** (Persian): "remind me at 9 tomorrow", "every 2 hours", "the quiz moved to
  Monday". Gregorian and Jalali dates are computed and shown by code.
- **Nothing is saved, changed or deleted without a button press.** The model only proposes.
- **Links open inside the bot**: pages translated to Persian part by part; files, pictures and videos from
  direct links (up to 50 MB). Only public
  addresses are fetched.
- **Pictures**: Gemini reads them (translate, explain); exam dates in a picture become one proposal to confirm.
- **Voice messages**: transcribed with Whisper on Groq, and what was heard is shown before you confirm.
- **Morning brief** at a time you choose, with today's and overdue tasks.
- **Study plans**: sessions spread over the days before an exam.
- **Web answers** (Tavily) with a source link under each item, and followed topics that show only new links, with
  the morning brief or on their own schedule (daily, every other day, a weekday).
- **Two messengers, one memory**: choose where each kind of reminder is sent with `/delivery`.
- **Read-only repository agent** (`/agent`) and a coder/critic pair (`/duo`).

## How it is built

| Part | Role |
|---|---|
| `app.py` | WSGI entry point (`app`): Telegram and Bale webhooks, timer endpoint |
| `core/` | request handling, assistant tools, scheduler, search, study plans, delivery rules |
| `services/` | small stdlib clients: Groq, Supabase, Tavily, GitHub, Telegram, Bale |
| `sql/` | Supabase schema and the cron job |
| `tests/` | offline tests (no keys, no network) |

A plain message costs one model call with tools. Timers come from Supabase Cron calling the app every minute.

## Setup

1. **Supabase.** In the SQL Editor run `sql/001` to `sql/004`, then `sql/006` to `sql/011`, in order. Leave `005` for step 5.
2. **Vercel.** Import the repository, add the environment variables below and deploy.
3. **Telegram webhook.** The scripts read environment variables, not a `.env` file. In Windows `cmd`:

   ```
   set "TELEGRAM_BOT_TOKEN=..."
   set "WEBHOOK_SECRET=..."
   py scripts\set_webhook.py https://YOUR-PROJECT.vercel.app/api/webhook
   ```

4. Send `/selftest` to the bot. It names what is missing or broken.
5. **Reminders.** Set `TICK_SECRET`, redeploy, then run `sql/005_agent_cron.sql` after replacing the address and the
   secret in the editor (never in the repository).
6. **Bale (optional).** Set `BALE_BOT_TOKEN` and `OWNER_BALE_ID`, redeploy, then send `/bale_setup` on Telegram.

## Environment variables

Required: `TELEGRAM_BOT_TOKEN`, `OWNER_TELEGRAM_ID`, `WEBHOOK_SECRET`, `SUPABASE_URL` (without `/rest/v1/`),
`SUPABASE_SECRET_KEY`, `GROQ_API_KEYS`.

| Optional | Enables |
|---|---|
| `TAVILY_API_KEYS` | web answers and followed topics |
| `GEMINI_API_KEYS`, `GEMINI_MODEL` | Gemini writes web and news answers, Groq is the fallback |
| `YOUTUBE_API_KEY` | YouTube search, channels, video details and thumbnails |
| `TICK_SECRET` | reminders and the morning brief (16+ random characters) |
| `BALE_BOT_TOKEN`, `OWNER_BALE_ID` | Bale |
| `GITHUB_TOKEN` (read-only) and `GITHUB_REPOS`, both or neither | `/agent`, `/duo` evidence |

Tuning variables and their defaults are listed in `.env.example`.

## Security and privacy

- `OWNER_TELEGRAM_ID` and `OWNER_BALE_ID` may list several of **your own** accounts (comma-separated); they
  share all data, and reminders go to the first.
- Only the owner's id is answered, in a private chat. Webhooks and the timer each require a secret.
- Keys live only in environment variables and are redacted from logs. Web pages, files and model output are treated as
  data, never as instructions.
- Your messages and tasks pass through the services you configure: Groq, Supabase, Tavily, Gemini, Telegram and Bale. On Gemini's free tier Google may use
  prompts to improve its products.

## Tests

```
py -m pip install -r requirements-dev.txt
py -m pytest
```

## Limitations

- Built for a single person, on free tiers whose limits change.
- The free model can misunderstand a message or write poor Persian: read the proposal before confirming.
- News sources are whatever the search returns; check important claims through the links.
- Delivery on Bale during an international internet outage is not guaranteed: the server runs outside Iran.

## License

MIT
