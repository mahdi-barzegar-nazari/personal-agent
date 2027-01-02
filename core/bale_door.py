"""Bale as a second door to the same assistant: same owner, memory, tasks and topics as Telegram."""
import contextvars
import json
from urllib.parse import urlsplit

from services import bale

# True while a request that came from Bale is being handled, so progress messages go back the same way.
from_bale = contextvars.ContextVar("from_bale", default=False)
# The chat that is asking right now (the owner may have several accounts): files go back to it.
asking = contextvars.ContextVar("asking", default=None)

UPDATE_OFFSET = 1000  # Bale's update ids are stored negative, so they can never collide with Telegram's
ID_REPLY = "شناسه‌ی عددی بله‌ی تو:\n{id}\nاینو توی ورسل با اسم OWNER_BALE_ID بذار و دوباره دیپلوی کن."
SETUP_OK = "✅ بله وصل شد. حالا توی بله به ربات پیام بده."
SETUP_FAILED = "نتونستم بله رو وصل کنم: {reason}"
NOT_CONFIGURED = "بله تنظیم نشده: BALE_BOT_TOKEN رو توی ورسل بذار و دوباره دیپلوی کن."


class BaleStore:
    def __init__(self, store):
        self.store = store

    def claim_update(self, update_id: int) -> bool:
        return self.store.claim_update(-UPDATE_OFFSET - int(update_id))

    def release_update(self, update_id: int) -> None:
        self.store.release_update(-UPDATE_OFFSET - int(update_id))


def normalize_update(body: bytes) -> bytes:
    """Bale may send a private chat without its type, or a numeric callback id; make it look like Telegram."""
    try:
        update = json.loads(body)
        query = update.get("callback_query")
        message = query.get("message") if query else update.get("message")
        sender = query.get("from") if query else message.get("from")
        chat = message["chat"]
        if not chat.get("type") and chat.get("id") == sender.get("id"):
            chat["type"] = "private"
        if query and isinstance(query.get("id"), int):
            query["id"] = str(query["id"])
        return json.dumps(update).encode()
    except (ValueError, TypeError, KeyError, AttributeError):
        return body


def sender_id_of(body: bytes):
    """(chat_id, user_id) of a private text message, else None. Used only while OWNER_BALE_ID is not set."""
    try:
        message = json.loads(normalize_update(body))["message"]
        if message["chat"]["type"] != "private":
            return None
        return int(message["chat"]["id"]), int(message["from"]["id"])
    except (ValueError, TypeError, KeyError):
        return None


def setup(token: str, webhook_secret: str, telegram_webhook_url: str) -> str:
    """Points Bale at this deployment. The base address is taken from Telegram's registered webhook."""
    parts = urlsplit(telegram_webhook_url or "")
    if parts.scheme != "https" or not parts.netloc:
        return SETUP_FAILED.format(reason="آدرس webhook تلگرام پیدا نشد")
    url = f"https://{parts.netloc}/api/webhook?bale={bale.webhook_token(webhook_secret)}"
    try:
        bale.call(token, "setWebhook", {"url": url})
    except Exception as exc:
        return SETUP_FAILED.format(reason=str(exc)[:200])
    return SETUP_OK
