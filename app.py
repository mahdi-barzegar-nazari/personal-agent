"""Vercel entrypoint: a plain WSGI app named `app` (no framework, no dependencies).

POST (any path)  -> Telegram webhook, protected by the secret header.
GET  (any path)  -> config health check: names of missing settings only, never values.
"""
import hmac
import json
import logging
from urllib.parse import parse_qs
import os
import sys

# Make the project root importable no matter where Vercel runs this file from.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from config import Settings  # noqa: E402
from core import webhook  # noqa: E402
from core.agent import Agent  # noqa: E402
from core import bale_door, delivery  # noqa: E402
from core.assistant import TaskAssistant  # noqa: E402
from core.tools import NoTools, RepoTools  # noqa: E402
from core.chat import Responder  # noqa: E402
from core.duo import CODER_PROMPT, CRITIC_PROMPT, REVISER_PROMPT, Duo  # noqa: E402
from core.evidence import EvidenceBuilder  # noqa: E402
from core.reader import Reader, plain  # noqa: E402
from core.scheduler import Scheduler  # noqa: E402
from core.selftest import SelfTest  # noqa: E402
from core.vision import Vision, VisionError, fetch_image  # noqa: E402
from core.voice import make_listener  # noqa: E402
from core.web import WebSearch  # noqa: E402
from core.youtube import YouTube  # noqa: E402
from services import bale, fetch, telegram_api, telegram_format  # noqa: E402
from services.github import GitHubReader  # noqa: E402
from services.llm import GEMINI_BASE_URL, FirstOf, GroqClient  # noqa: E402
from services.speech import Transcriber, silence  # noqa: E402
from services.memory import Memory, Usage  # noqa: E402
from services.store import SupabaseStore  # noqa: E402
from services.supabase_rest import RestClient  # noqa: E402
from services.tasks import TaskStore  # noqa: E402
from services.tavily import TavilyClient  # noqa: E402
from services.youtube import YouTubeClient  # noqa: E402
from utils.log import setup_logging  # noqa: E402

setup_logging()
log = logging.getLogger("agent.app")


def _delivery(settings):
    """(progress, broadcast). progress answers where the request came from; broadcast is for what the bot sends on
    its own (reminders, brief, topics): to Telegram and to Bale, and it counts as sent if either one got it."""
    def to_bale(reply):
        bale.send_reply(settings.bale_token, settings.bale_owner, reply)

    bale_ready = bool(settings.bale_token and settings.bale_owner)

    def progress(chat_id, text):
        if bale_ready and bale_door.from_bale.get():
            return to_bale(text)
        telegram_format.send_formatted(settings.telegram_token, chat_id, text)

    def broadcast(chat_id, reply, target="both"):
        senders = {"telegram": lambda: telegram_format.send_reply(settings.telegram_token, chat_id, reply)}
        if bale_ready:
            senders["bale"] = lambda: to_bale(reply)
        delivery.deliver(target, senders)

    return progress, broadcast


def _viewer(token, responder, owner_id, api=None):
    def see(_, picture, caption):
        try:
            data, mime = fetch_image(token, picture, api=api)
        except VisionError as exc:
            return str(exc)
        return responder.see(owner_id, data, mime, caption)

    return see


def _bale_deps(settings, store, responder, assistant, came_from, transcriber, decorate):
    """The same assistant behind Bale: replies go to the Bale chat, everything is stored under the Telegram owner."""
    def answer_message(chat_id, text):
        came_from("bale")
        bale_door.asking.set(chat_id)
        return responder.respond(settings.owner_id, text)

    def press(chat_id, data):
        came_from("bale")
        bale_door.asking.set(chat_id)
        return assistant.press(settings.owner_id, data)

    return webhook.Deps(
        owner_id=settings.bale_owners,
        webhook_secret=bale.webhook_token(settings.webhook_secret),
        store=bale_door.BaleStore(store),
        send=lambda chat_id, reply: bale.send_reply(settings.bale_token, chat_id, decorate(reply)),
        listen=make_listener(settings.bale_token, transcriber, api=bale.API),
        see=_viewer(settings.bale_token, responder, settings.owner_id, api=bale.API),
        respond=answer_message,
        press=press,
        edit=lambda chat_id, message_id, text: bale.edit_message(settings.bale_token, chat_id, message_id, text),
        answer=lambda callback_id, alert="": bale.answer_callback(settings.bale_token, callback_id, alert),
    )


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
    progress, broadcast = _delivery(settings)
    reader = GitHubReader(settings.github_token, settings.github_repos) if settings.agent_enabled else None
    agent = None
    if reader:
        agent = Agent(
            llm, RepoTools(reader),
            max_steps=settings.agent_max_steps, max_output_tokens=settings.max_output_tokens,
            max_request_tokens=settings.request_token_budget,
            notify=progress,
        )
    critic_llm = GroqClient(settings.groq_keys, settings.critic_models, reasoning_effort=settings.reasoning_effort)
    notify = progress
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
    gemini = None
    if settings.gemini_keys:  # only for web and news answers; tasks and chat stay on Groq
        gemini = GroqClient(settings.gemini_keys, settings.gemini_models, base_url=GEMINI_BASE_URL, deadline=30)
    web = None
    if settings.tavily_keys:
        writer = FirstOf(gemini, llm) if gemini else llm
        web = WebSearch(TavilyClient(settings.tavily_keys), writer, max_output_tokens=settings.max_output_tokens,
                        backup=GroqClient(settings.groq_keys, settings.critic_models,
                                          reasoning_effort=settings.reasoning_effort))
    tasks = TaskStore(rest)

    def send_file(data, name, caption):
        if settings.bale_owner and settings.bale_token and bale_door.from_bale.get():
            telegram_api.send_file(settings.bale_token, bale_door.asking.get() or settings.bale_owner, data, name, caption,
                                   api=bale.API)
        else:
            telegram_api.send_file(settings.telegram_token, bale_door.asking.get() or settings.owner_id, data, name, caption)

    link_reader = Reader(tasks, FirstOf(gemini, llm) if gemini else llm, send_file, fetch.get,
                    extractor=TavilyClient(settings.tavily_keys) if settings.tavily_keys else None)

    eyes = None
    if settings.gemini_keys:  # pictures need a model that sees; only the picture and its caption go there
        eyes = Vision(GroqClient(settings.gemini_keys, settings.gemini_models, base_url=GEMINI_BASE_URL,
                                 timeout=45, deadline=70))
    youtube = youtube_check = None
    if settings.youtube_keys:
        youtube_client = YouTubeClient(settings.youtube_keys)
        youtube = YouTube(youtube_client, fetch.get, send_file)

        def youtube_check():
            if not youtube_client.channel(handle="@YouTube"):
                raise RuntimeError("جواب خالی بود")
            return "کلید OK"

    def decorate(reply):
        return link_reader.with_open_buttons(settings.owner_id, reply)
    transcriber = Transcriber(settings.groq_keys)

    def speech_check():
        transcriber.transcribe(silence(), "voice.wav")
        return "تبدیل گفتار جواب داد"

    bale_setup = bale_check = None
    if settings.bale_token:
        bale_setup = lambda: bale_door.setup(  # noqa: E731
            settings.bale_token, settings.webhook_secret,
            telegram_api.get_webhook_info(settings.telegram_token).get("url", ""))

        def bale_check():
            bale.call(settings.bale_token, "getMe", {})
            return "توکن OK" if settings.bale_owner else "توکن OK، ولی OWNER_BALE_ID تنظیم نشده"
    assistant = TaskAssistant(llm, tasks, max_output_tokens=settings.max_output_tokens,
                              reminders_on=settings.reminders_enabled, web=web,
                              bale_ready=bool(settings.bale_token and settings.bale_owner), reader=link_reader, youtube=youtube,
                              eyes=eyes,
                              door=lambda: "bale" if bale_door.from_bale.get() else "telegram")

    two_doors = bool(settings.bale_token and settings.bale_owner)

    wrapped = two_doors or len(settings.owner_ids) > 1  # another chat than the stored one may be asking

    def came_from(door):
        """Remembered for "send it where I was last"; only matters once there are two doors."""
        if two_doors:
            try:
                tasks.set_last_door(settings.owner_id, door)
            except Exception as exc:
                log.error("Could not remember the last messenger (%s: %s)", type(exc).__name__, exc)

    def telegram_message(chat_id, text):
        came_from("telegram")
        bale_door.asking.set(chat_id)
        return responder.respond(settings.owner_id, text)

    def telegram_press(chat_id, data):
        came_from("telegram")
        bale_door.asking.set(chat_id)
        return assistant.press(settings.owner_id, data)
    def send_on_own(chat_id, reply, target="both"):
        """Reminders, the brief and topic news; remembered, so "the third one" can be asked about afterwards."""
        broadcast(chat_id, decorate(reply), target)
        try:
            memory.append_pair(settings.owner_id, "[پیام خودکار ربات]", plain(reply)[:3000])
        except Exception as exc:
            log.error("Could not remember an automatic message (%s: %s)", type(exc).__name__, exc)

    scheduler = Scheduler(tasks, send_on_own,
                          settings.owner_id, 
                          news=assistant.topic_news if web else None, remember=assistant.remember_links)
    selftest = SelfTest(store, memory, usage, llm, list(dict.fromkeys(settings.groq_models + settings.critic_models)), reader,
                        webhook_info=lambda: telegram_api.get_webhook_info(settings.telegram_token),
                        tasks=tasks, gemini=gemini, speech=speech_check, youtube=youtube_check,
                        timer_owner=settings.owner_id, timer_on=settings.reminders_enabled, bale_check=bale_check)
    responder = Responder(
        llm, memory, usage, agent=agent, selftest=selftest, duo=duo, web=web, assistant=assistant, bale_setup=bale_setup,
        model_name=" → ".join(settings.groq_models), key_count=len(settings.groq_keys), daily_limit=settings.daily_limit,
        daily_warn=settings.daily_warn,
        history_messages=settings.history_messages, max_output_tokens=settings.max_output_tokens,
    )
    deps = webhook.Deps(
        owner_id=settings.owner_ids,
        webhook_secret=settings.webhook_secret,
        store=store,
        send=lambda chat_id, reply: telegram_format.send_reply(settings.telegram_token, chat_id, decorate(reply)),
        # with only one messenger there is no "where was I last" to remember
        respond=telegram_message if wrapped else responder.respond,
        press=telegram_press if wrapped else assistant.press,
        listen=make_listener(settings.telegram_token, transcriber),
        see=_viewer(settings.telegram_token, responder, settings.owner_id),
        tick=scheduler.run if settings.reminders_enabled else None,
        tick_secret=settings.tick_secret,
        edit=lambda chat_id, message_id, text: telegram_format.edit_formatted(
            settings.telegram_token, chat_id, message_id, text),
        answer=lambda callback_id, alert="": telegram_api.answer_callback(settings.telegram_token, callback_id, alert),
    )
    if settings.bale_token and settings.bale_owner:
        deps.bale = _bale_deps(settings, store, responder, assistant, came_from, transcriber, decorate)
    elif settings.bale_token:
        def hello(body):
            ids = bale_door.sender_id_of(body)
            if ids:
                bale.send_reply(settings.bale_token, ids[0], bale_door.ID_REPLY.format(id=ids[1]))
        deps.bale_hello = hello
        deps.webhook_secret_bale = bale.webhook_token(settings.webhook_secret)
    return deps, []


_deps_factory = _build_deps  # tests replace this

_STATUS = {200: "200 OK", 400: "400 Bad Request", 403: "403 Forbidden", 405: "405 Method Not Allowed",
           413: "413 Payload Too Large", 500: "500 Internal Server Error"}


def _respond(start_response, status: int, body: bytes = b"", content_type: str = "text/plain"):
    start_response(_STATUS.get(status, f"{status} Error"),
                   [("Content-Type", content_type), ("Content-Length", str(len(body)))])
    return [body]


def _handle_bale(deps, body: bytes, token: str) -> int:
    if deps.bale:
        context = bale_door.from_bale.set(True)
        try:
            return webhook.handle(deps.bale, bale_door.normalize_update(body), token)
        finally:
            bale_door.from_bale.reset(context)
    if deps.bale_hello and hmac.compare_digest(token.encode(), deps.webhook_secret_bale.encode()):
        try:
            deps.bale_hello(body)
        except Exception as exc:
            log.error("Could not answer on Bale (%s: %s)", type(exc).__name__, exc)
        return 200
    return 403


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
    bale_token = parse_qs(environ.get("QUERY_STRING", "")).get("bale", [None])[0]
    if bale_token is not None:
        return _respond(start_response, _handle_bale(deps, body, bale_token))
    status = webhook.handle(deps, body, environ.get("HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN"))
    return _respond(start_response, status)
