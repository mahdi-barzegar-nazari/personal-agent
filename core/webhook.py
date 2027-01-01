"""Webhook logic with no HTTP-server or network code of its own, so it can be tested directly.

Order matters: secret check -> parse -> owner check -> dedupe -> reply -> send.
Strangers are rejected before anything touches the database.
"""
import hmac
import json
import logging
from dataclasses import dataclass
from typing import Callable, Optional

from core import auth
from core.outgoing import Send
from core.vision import image_of
from core.voice import HEARD, VoiceError

log = logging.getLogger("agent.webhook")

MAX_BODY_BYTES = 1_000_000
INTERNAL_ERROR = "یه خطای داخلی پیش اومد؛ لاگ ورسل رو ببین."
BUTTON_FAILED = "نشد. چیزی عوض نشد یا معلوم نیست؛ لیست رو با /tasks چک کن و اگه لازم بود دوباره بزن."


@dataclass
class Deps:
    owner_id: int
    webhook_secret: str
    store: object                      # needs claim_update(int) -> bool and release_update(int)
    send: Callable[[int, str], None]   # send(chat_id, text); raises on failure
    respond: Callable[[int, str], str]  # respond(chat_id, text) -> reply (see telegram_format.send_reply)
    press: Callable = None             # press(chat_id, data) -> new text for the message whose button was pressed
    edit: Callable = None              # edit(chat_id, message_id, text)
    answer: Callable = None            # answer(callback_id, alert_text="")
    tick: Callable = None              # tick() -> summary; None when reminders are off
    tick_secret: str = ""
    bale: object = None                # the Deps for requests from Bale, when its token is set
    bale_hello: Callable = None        # bale_hello(body): only answers with the sender's id until the owner is set
    webhook_secret_bale: str = ""
    listen: Callable = None            # listen(voice) -> text; raises core.voice.VoiceError with a message
    see: Callable = None               # see(chat_id, picture, caption) -> reply


def handle(deps: Deps, body: bytes, secret_header: Optional[str]) -> int:
    """Return the HTTP status code to answer Telegram with."""
    if not hmac.compare_digest((secret_header or "").encode(), deps.webhook_secret.encode()):
        log.warning("Rejected a request with a wrong or missing secret header.")
        return 403
    if len(body) > MAX_BODY_BYTES:
        return 413
    try:
        update = json.loads(body)
    except ValueError:
        return 400
    if not isinstance(update, dict):
        return 400

    message = update.get("message")
    update_id = update.get("update_id")
    if isinstance(update.get("callback_query"), dict) and deps.press:
        return _button(deps, update["callback_query"], update_id)
    if not isinstance(message, dict) or isinstance(update_id, bool) or not isinstance(update_id, int):
        return 200  # not a plain message update: nothing to do
    text = message.get("text")
    sender = message.get("from") if isinstance(message.get("from"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    voice = message.get("voice") or message.get("audio")
    picture = image_of(message) if deps.see else None
    if not isinstance(text, str) and not (isinstance(voice, dict) and deps.listen) and not picture:
        return 200

    if not auth.should_handle(sender.get("id"), chat.get("type", ""), deps.owner_id):
        log.info("Ignored a message from a non-owner or a non-private chat.")  # never log ids or text
        return 200

    try:
        first_time = deps.store.claim_update(update_id)
    except Exception as exc:  # fail closed: 500 makes Telegram retry later instead of risking a double run
        log.error("Could not record the update (%s: %s); asking Telegram to retry.", type(exc).__name__, exc)
        return 500
    if not first_time:
        log.info("Skipped a duplicate update.")
        return 200

    try:
        if isinstance(text, str):
            reply = deps.respond(chat["id"], text)
        elif picture:
            reply = deps.see(chat["id"], picture, str(message.get("caption") or ""))
        else:
            reply = _answer_voice(deps, chat["id"], voice)
    except Exception as exc:  # the update is already claimed: answer with an error instead of retrying
        log.error("Building the reply failed (%s: %s).", type(exc).__name__, exc)
        reply = INTERNAL_ERROR

    try:
        deps.send(chat["id"], reply)
    except Exception as exc:
        log.error("Sending the reply failed (%s: %s); releasing the update so a retry can work.", type(exc).__name__, exc)
        try:
            deps.store.release_update(update_id)
        except Exception:
            log.error("Could not release the update either.")
        return 500
    log.info("Replied to the owner.")
    return 200


def _button(deps: Deps, query: dict, update_id) -> int:
    """A pressed inline button. Same rules as messages: owner only, private chat, each update once."""
    sender = query.get("from") if isinstance(query.get("from"), dict) else {}
    message = query.get("message") if isinstance(query.get("message"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    message_id, data, callback_id = message.get("message_id"), query.get("data"), query.get("id")
    if not (isinstance(update_id, int) and isinstance(message_id, int) and isinstance(data, str)
            and isinstance(callback_id, str)):
        return 200
    if not auth.should_handle(sender.get("id"), chat.get("type", ""), deps.owner_id):
        log.info("Ignored a button press from a non-owner or a non-private chat.")
        return 200
    try:
        if not deps.store.claim_update(update_id):
            return 200
    except Exception as exc:
        log.error("Could not record the update (%s: %s); asking Telegram to retry.", type(exc).__name__, exc)
        return 500

    text, alert = None, ""
    try:
        text = deps.press(chat["id"], data)
    except Exception as exc:  # keep the buttons, so the owner can press again
        log.error("Handling a button failed (%s: %s).", type(exc).__name__, exc)
        alert = BUTTON_FAILED
    try:
        deps.answer(callback_id, alert)
    except Exception as exc:  # only the spinner: not worth failing the request
        log.error("Answering the button failed (%s).", type(exc).__name__)
    if isinstance(text, Send):
        try:
            deps.send(chat["id"], text.reply)
        except Exception as exc:
            log.error("Could not send what a button asked for (%s: %s).", type(exc).__name__, exc)
    elif text is not None:
        try:
            deps.edit(chat["id"], message_id, text)
        except Exception as exc:
            log.error("Editing the message failed (%s: %s).", type(exc).__name__, exc)
            try:
                deps.send(chat["id"], text)
            except Exception:
                log.error("Could not send the button result either.")
    return 200


def handle_tick(deps: Deps, secret_header: str):
    """(status, summary) for the timer call from Supabase Cron."""
    if not deps.tick or not hmac.compare_digest((secret_header or "").encode(), deps.tick_secret.encode()):
        return 403, None
    try:
        return 200, deps.tick()
    except Exception as exc:
        log.error("Timer tick failed (%s: %s).", type(exc).__name__, exc)
        return 500, None


def _answer_voice(deps: Deps, chat_id: int, voice: dict):
    """What was heard comes first, so a wrong word is visible before anything is confirmed."""
    try:
        heard = deps.listen(voice)
    except VoiceError as exc:
        return str(exc)
    reply = deps.respond(chat_id, heard)
    return [HEARD.format(text=heard), *(reply if isinstance(reply, list) else [reply])]
