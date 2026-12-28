"""Bale Bot API: Telegram-shaped, at tapi.bale.ai. Differences that matter here: setWebhook takes only a url (no
secret header, so the secret travels in the url), and there is no parse_mode, so messages go as plain text.

Errors never contain the request url (it holds the token).
"""
import hashlib
import hmac
import re

from core.outgoing import Outgoing
from services import telegram_api, telegram_format

API = "https://tapi.bale.ai"


def webhook_token(webhook_secret: str) -> str:
    """The secret part of Bale's webhook url, derived so no extra setting is needed and the Telegram one stays hidden."""
    return hmac.new(webhook_secret.encode(), b"bale-webhook", hashlib.sha256).hexdigest()[:40]


def call(token: str, method: str, payload: dict):
    return telegram_api.call(token, method, payload, api=API)


def _plain(text: str) -> str:
    # Bale does not link a command glued to the invisible right-to-left mark that starts each line
    links = []

    def hold(match):  # keep code-built links out of the plain rendering, then write them the way Bale reads them
        label = re.sub(r"[\[\]]", "", match[1])
        url = match[2].replace("(", "%28").replace(")", "%29")
        links.append(f"[{label}]({url})")
        return f"\x03{len(links) - 1}\x03"

    plain = telegram_format.render(telegram_format.LINK_PATTERN.sub(hold, text), False)
    plain = plain.replace("\u200f/", "\u200f /")
    return re.sub("\x03(\\d+)\x03", lambda m: links[int(m[1])], plain)


def send_reply(token: str, chat_id: int, reply) -> None:
    """Like telegram_format.send_reply: raises only if nothing at all was delivered."""
    delivered = False
    for item in reply if isinstance(reply, list) else [reply]:
        buttons = item.buttons if isinstance(item, Outgoing) else None
        copies = item.copies if isinstance(item, Outgoing) else None
        rows = item.rows if isinstance(item, Outgoing) else None
        text = item.text if isinstance(item, Outgoing) else item
        parts = telegram_format.split_message(telegram_format.normalize(text or "…"))
        for index, part in enumerate(parts):
            payload = {"chat_id": chat_id, "text": _plain(part)}
            if (buttons or copies or rows) and index == len(parts) - 1:
                payload["reply_markup"] = telegram_api.keyboard(buttons, copies or [], rows or [])
            try:
                try:
                    call(token, "sendMessage", payload)
                except telegram_api.TelegramError:
                    if not copies or "reply_markup" not in payload:
                        raise
                    del payload["reply_markup"]  # an older Bale may refuse copy buttons: the text matters more
                    call(token, "sendMessage", payload)
                delivered = True
            except telegram_api.TelegramError:
                if not delivered:
                    raise
                return


def edit_message(token: str, chat_id: int, message_id: int, reply) -> None:
    text, markup = reply, {"inline_keyboard": []}
    if isinstance(reply, Outgoing):
        text, markup = reply.text, telegram_api.keyboard(reply.buttons, reply.copies, reply.rows)
    call(token, "editMessageText", {"chat_id": chat_id, "message_id": message_id,
                                    "text": _plain(telegram_format.normalize(text)), "reply_markup": markup})


def answer_callback(token: str, callback_id: str, text: str = "") -> None:
    payload = {"callback_query_id": callback_id}
    if text:
        payload["text"] = text
    call(token, "answerCallbackQuery", payload)
