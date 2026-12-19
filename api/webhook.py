"""Vercel function: Telegram webhook (POST) and a small config health check (GET). Thin glue only."""
import json
import logging
import os
import sys
from http.server import BaseHTTPRequestHandler

# Make the project root importable no matter where Vercel runs this file from.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config import Settings  # noqa: E402
from core import webhook  # noqa: E402
from services import telegram_api  # noqa: E402
from services.store import SupabaseStore  # noqa: E402
from utils.log import setup_logging  # noqa: E402

setup_logging()
log = logging.getLogger("agent.api")


def _build_deps():
    """Returns (deps, problems). deps is None when the configuration is incomplete."""
    settings = Settings.from_env(os.environ)
    problems = settings.problems()
    if problems:
        return None, problems
    deps = webhook.Deps(
        owner_id=settings.owner_id,
        webhook_secret=settings.webhook_secret,
        store=SupabaseStore(settings.supabase_url, settings.supabase_key),
        send=lambda chat_id, text: telegram_api.send_message(settings.telegram_token, chat_id, text),
    )
    return deps, []


_deps_factory = _build_deps  # tests replace this


class handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: bytes = b"", content_type: str = "text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._reply(400)
        if length < 0 or length > webhook.MAX_BODY_BYTES:
            return self._reply(413)
        body = self.rfile.read(length)
        deps, problems = _deps_factory()
        if deps is None:
            log.error("Configuration incomplete: %s", "; ".join(problems))
            return self._reply(500)
        status = webhook.handle(deps, body, self.headers.get("X-Telegram-Bot-Api-Secret-Token"))
        self._reply(status)

    def do_GET(self):
        _, problems = _deps_factory()
        report = {"ok": not problems, "problems": problems}  # names of missing settings only, never values
        self._reply(200, json.dumps(report).encode(), "application/json")

    def log_message(self, *args):
        pass
