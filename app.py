"""Vercel entrypoint: a plain WSGI app named `app` (no framework, no dependencies).

POST (any path)  -> Telegram webhook, protected by the secret header.
GET  (any path)  -> config health check: names of missing settings only, never values.
"""
import json
import logging
import os
import sys

# Make the project root importable no matter where Vercel runs this file from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import Settings  # noqa: E402
from core import webhook  # noqa: E402
from core.agent import Agent  # noqa: E402
from core.assistant import TaskAssistant  # noqa: E402
from core.tools import NoTools, RepoTools  # noqa: E402
from core.chat import Responder  # noqa: E402
from core.duo import CODER_PROMPT, CRITIC_PROMPT, REVISER_PROMPT, Duo  # noqa: E402
from core.evidence import EvidenceBuilder  # noqa: E402
from core.scheduler import Scheduler  # noqa: E402
from core.selftest import SelfTest  # noqa: E402
from core.web import WebSearch  # noqa: E402
from services import telegram_api, telegram_format  # noqa: E402
from services.github import GitHubReader  # noqa: E402
from services.llm import GroqClient  # noqa: E402
from services.memory import Memory, Usage  # noqa: E402
from services.store import SupabaseStore  # noqa: E402
from services.supabase_rest import RestClient  # noqa: E402
from services.tasks import TaskStore  # noqa: E402
from services.tavily import TavilyClient  # noqa: E402
from utils.log import setup_logging  # noqa: E402

setup_logging()
log = logging.getLogger("agent.app")


def _build_deps():
    """Returns (deps, problems). deps is None when the configuration is incomplete."""
    settings = Settings.from_env(os.environ)
    problems = settings.problems()
    if problems:
        return None, problems
    rest = RestClient(settings.supabase_url, settings.supabase_key)
    llm = GroqClient(settings.groq_keys, settings.groq_models, reasoning_effort=settings.reasoning_effort)
    store = SupabaseStore(settings.supabase_url, settings.supabase_key)
    memory, usage = Memory(rest), Usage(rest)
    reader = GitHubReader(settings.github_token, settings.github_repos) if settings.agent_enabled else None
    agent = None
    if reader:
        agent = Agent(
            llm, RepoTools(reader),
            max_steps=settings.agent_max_steps, max_output_tokens=settings.max_output_tokens,
            max_request_tokens=settings.request_token_budget,
            notify=lambda chat_id, text: telegram_format.send_formatted(settings.telegram_token, chat_id, text),
        )
    critic_llm = GroqClient(settings.groq_keys, settings.critic_models, reasoning_effort=settings.reasoning_effort)
    notify = lambda chat_id, text: telegram_format.send_formatted(settings.telegram_token, chat_id, text)  # noqa: E731
    # Free tiers limit tokens per minute and per day, so the duo is built to need few model calls: only the coder may
    # explore the repo; the critic gets evidence gathered by code and answers in ONE call; the reviser needs no tools.
    budget = settings.request_token_budget
    duo_reader = GitHubReader(settings.github_token, settings.github_repos, chunk_chars=2500) if reader else None
    duo = Duo(
        Agent(llm, RepoTools(duo_reader) if duo_reader else NoTools(), max_steps=min(4, settings.agent_max_steps),
              max_output_tokens=int(settings.max_output_tokens * 2.5), max_tool_chars=12_000, deadline=70,
              system_prompt=CODER_PROMPT, max_request_tokens=budget),
        Agent(critic_llm, NoTools(), max_steps=1, max_output_tokens=int(settings.max_output_tokens * 1.5), deadline=50,
              system_prompt=CRITIC_PROMPT, max_request_tokens=budget),
        reviser=Agent(llm, NoTools(), max_steps=1, max_output_tokens=int(settings.max_output_tokens * 2.5), deadline=60,
                      system_prompt=REVISER_PROMPT, max_request_tokens=budget),
        evidence=EvidenceBuilder(duo_reader, settings.github_repos[0]) if duo_reader else None,
        max_rounds=settings.duo_max_rounds, notify=notify,
    )
    web = None
    if settings.tavily_keys:
        web = WebSearch(TavilyClient(settings.tavily_keys), llm, max_output_tokens=settings.max_output_tokens)
    tasks = TaskStore(rest)
    assistant = TaskAssistant(llm, tasks, max_output_tokens=settings.max_output_tokens,
                              reminders_on=settings.reminders_enabled, web=web)
    scheduler = Scheduler(tasks, lambda chat_id, reply: telegram_format.send_reply(
        settings.telegram_token, chat_id, reply), settings.owner_id, advise=assistant.advise,
                          news=assistant.topic_news if web else None, remember=assistant.remember_links)
    selftest = SelfTest(store, memory, usage, llm, list(dict.fromkeys(settings.groq_models + settings.critic_models)), reader,
                        webhook_info=lambda: telegram_api.get_webhook_info(settings.telegram_token),
                        tasks=tasks,
                        timer_owner=settings.owner_id, timer_on=settings.reminders_enabled)
    responder = Responder(
        llm, memory, usage, agent=agent, selftest=selftest, duo=duo, web=web, assistant=assistant,
        model_name=" → ".join(settings.groq_models), key_count=len(settings.groq_keys), daily_limit=settings.daily_limit,
        daily_warn=settings.daily_warn,
        history_messages=settings.history_messages, max_output_tokens=settings.max_output_tokens,
    )
    deps = webhook.Deps(
        owner_id=settings.owner_id,
        webhook_secret=settings.webhook_secret,
        store=store,
        send=lambda chat_id, reply: telegram_format.send_reply(settings.telegram_token, chat_id, reply),
        respond=responder.respond,
        press=assistant.press,
        tick=scheduler.run if settings.reminders_enabled else None,
        tick_secret=settings.tick_secret,
        edit=lambda chat_id, message_id, text: telegram_format.edit_formatted(
            settings.telegram_token, chat_id, message_id, text),
        answer=lambda callback_id, alert="": telegram_api.answer_callback(settings.telegram_token, callback_id, alert),
    )
    return deps, []


_deps_factory = _build_deps  # tests replace this

_STATUS = {200: "200 OK", 400: "400 Bad Request", 403: "403 Forbidden", 405: "405 Method Not Allowed",
           413: "413 Payload Too Large", 500: "500 Internal Server Error"}


def _respond(start_response, status: int, body: bytes = b"", content_type: str = "text/plain"):
    start_response(_STATUS.get(status, f"{status} Error"),
                   [("Content-Type", content_type), ("Content-Length", str(len(body)))])
    return [body]


def app(environ, start_response):
    method = environ.get("REQUEST_METHOD", "GET")

    if method == "GET":
        _, problems = _deps_factory()
        report = {"ok": not problems, "problems": problems}
        return _respond(start_response, 200, json.dumps(report).encode(), "application/json")

    if method != "POST":
        return _respond(start_response, 405)

    try:
        length = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        return _respond(start_response, 400)
    if length < 0:
        return _respond(start_response, 400)
    if length > webhook.MAX_BODY_BYTES:
        return _respond(start_response, 413)
    body = environ["wsgi.input"].read(length) if length else b""

    deps, problems = _deps_factory()
    if deps is None:
        log.error("Configuration incomplete: %s", "; ".join(problems))
        return _respond(start_response, 500)
    tick_header = environ.get("HTTP_X_TICK_SECRET")
    if tick_header is not None:  # the timer is recognised by its header, whatever path it came through
        status, summary = webhook.handle_tick(deps, tick_header)
        payload = json.dumps(summary).encode() if summary is not None else b""
        return _respond(start_response, status, payload, "application/json")
    status = webhook.handle(deps, body, environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"))
    return _respond(start_response, status)
