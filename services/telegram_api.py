"""Minimal Telegram Bot API client (stdlib only). Errors never contain the request URL (it holds the token)."""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import uuid

from utils.log import redact

API = "https://api.telegram.org"

log = logging.getLogger("agent.telegram_api")


class TelegramError(Exception):
    pass


def call(token: str, method: str, payload: dict, timeout: float = 10, api: str = None):
    request = urllib.request.Request(
        f"{api or API}/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = ""
        try:  # Telegram explains refusals in the JSON body, e.g. "can't parse entities"
            detail = str(json.loads(exc.read(2000)).get("description", ""))[:200]
        except Exception:
            pass
        suffix = f" ({redact(detail)})" if detail else ""
        raise TelegramError(f"{method} failed: HTTP {exc.code}{suffix}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        # the reason says why the host was unreachable (DNS, TLS, refused, timeout); ValueError may quote the url
        reason = getattr(exc, "reason", None) if isinstance(exc, urllib.error.URLError) else None
        suffix = f" ({redact(str(reason))[:150]})" if reason else ""
        raise TelegramError(f"{method} failed: {type(exc).__name__}{suffix}") from None
    if not body.get("ok"):
        raise TelegramError(f"{method} rejected: {body.get('description', 'unknown error')}")
    return body.get("result")


def keyboard(buttons, copies=(), more=()) -> dict:
    def button(label, data):  # data: callback data, or {"copy": text} for a copy-to-clipboard button
        if isinstance(data, dict):
            return {"text": label, "copy_text": {"text": data["copy"]}}
        return {"text": label, "callback_data": data}

    rows = [[button(*item) for item in row] for row in (buttons, *more) if row]
    copy = [{"text": f"📋 {label}", "copy_text": {"text": text}} for label, text in copies]
    return {"inline_keyboard": rows + [copy[i:i + 2] for i in range(0, len(copy), 2)]}


def send_message(token: str, chat_id: int, text: str, parse_mode=None, buttons=None, copies=None, rows=None) -> None:
    payload = {"chat_id": chat_id, "text": text, "link_preview_options": {"is_disabled": True}}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if buttons or copies or rows:
        payload["reply_markup"] = keyboard(buttons or [], copies or [], rows or [])
    call(token, "sendMessage", payload)


def edit_message(token: str, chat_id: int, message_id: int, text: str, parse_mode=None, markup=None) -> None:
    """Replaces the text; without reply_markup Telegram also removes the buttons."""
    payload = {"chat_id": chat_id, "message_id": message_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    if markup:
        payload["reply_markup"] = markup
    call(token, "editMessageText", payload)


def answer_callback(token: str, callback_id: str, text: str = "") -> None:
    """Stops the spinner on the pressed button; a non-empty text is shown as an alert."""
    payload = {"callback_query_id": callback_id}
    if text:
        payload.update(text=text, show_alert=True)
    call(token, "answerCallbackQuery", payload)


def set_webhook(token: str, url: str, secret: str):
    return call(token, "setWebhook", {
        "url": url,
        "secret_token": secret,
        "allowed_updates": ["message", "callback_query"],
        "drop_pending_updates": True,
    })


def get_webhook_info(token: str):
    return call(token, "getWebhookInfo", {})


def download(token: str, file_path: str, limit: int, api: str = None) -> bytes:
    """A file the bot was sent. The url holds the token, so errors never include it."""
    url = f"{api or API}/file/bot{token}/{urllib.parse.quote(file_path, safe='/:')}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url), timeout=30) as response:
            data = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        raise TelegramError(f"download failed: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise TelegramError(f"download failed: {type(exc).__name__}") from None
    if len(data) > limit:
        raise TelegramError("download failed: file too large")
    return data


MAX_PHOTO_BYTES = 10 * 1024 * 1024  # larger pictures are only accepted as documents
_PHOTO = (".jpg", ".jpeg", ".png", ".webp")
_VIDEO = (".mp4", ".mov", ".m4v")


def _upload(token: str, method: str, field: str, chat_id: int, data: bytes, name: str, caption: str, api) -> None:
    boundary = uuid.uuid4().hex
    fields = {"chat_id": str(chat_id), "caption": caption[:1000]}
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
                    for key, value in fields.items())
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{name}"\r\n'
             "Content-Type: application/octet-stream\r\n\r\n").encode() + data
    body += f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(f"{api or API}/bot{token}/{method}", data=body, method="POST",
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            response.read(100_000)
    except urllib.error.HTTPError as exc:
        raise TelegramError(f"{method} failed: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise TelegramError(f"{method} failed: {type(exc).__name__}") from None


def send_document(token: str, chat_id: int, data: bytes, name: str, caption: str = "", api: str = None) -> None:
    _upload(token, "sendDocument", "document", chat_id, data, name, caption, api)


def send_file(token: str, chat_id: int, data: bytes, name: str, caption: str = "", api: str = None) -> None:
    """A picture or video is sent so it shows in the chat; if that is refused, as a plain document."""
    lower = name.lower()
    kind = None
    if lower.endswith(_PHOTO) and len(data) <= MAX_PHOTO_BYTES:
        kind = ("sendPhoto", "photo")
    elif lower.endswith(_VIDEO):
        kind = ("sendVideo", "video")
    if kind:
        try:
            return _upload(token, *kind, chat_id, data, name, caption, api)
        except TelegramError as exc:
            log.warning("%s; sending as a document instead", exc)
    send_document(token, chat_id, data, name, caption, api)
