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

log = logging.getLogger("agent.webhook")

MAX_BODY_BYTES = 1_000_000
INTERNAL_ERROR = "یه خطای داخلی پیش اومد؛ لاگ ورسل رو ببین."


@dataclass
class Deps:
    owner_id: int
    webhook_secret: str
    store: object                      # needs claim_update(int) -> bool and release_update(int)
    send: Callable[[int, str], None]   # send(chat_id, text); raises on failure
    respond: Callable[[int, str], str]  # respond(chat_id, text) -> reply text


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
    if not isinstance(message, dict) or isinstance(update_id, bool) or not isinstance(update_id, int):
        return 200  # not a plain message update: nothing to do
    text = message.get("text")
    sender = message.get("from") if isinstance(message.get("from"), dict) else {}
    chat = message.get("chat") if isinstance(message.get("chat"), dict) else {}
    if not isinstance(text, str):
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
        reply = deps.respond(chat["id"], text)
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
