"""Minimal Telegram Bot API client (stdlib only). Errors never contain the request URL (it holds the token)."""
import json
import urllib.error
import urllib.request

from utils.log import redact

API = "https://api.telegram.org"


class TelegramError(Exception):
    pass


def call(token: str, method: str, payload: dict, timeout: float = 10):
    request = urllib.request.Request(
        f"{API}/bot{token}/{method}",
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
        raise TelegramError(f"{method} failed: {type(exc).__name__}") from None
    if not body.get("ok"):
        raise TelegramError(f"{method} rejected: {body.get('description', 'unknown error')}")
    return body.get("result")


def send_message(token: str, chat_id: int, text: str, parse_mode=None) -> None:
    payload = {"chat_id": chat_id, "text": text}
    if parse_mode:
        payload["parse_mode"] = parse_mode
    call(token, "sendMessage", payload)


def set_webhook(token: str, url: str, secret: str):
    return call(token, "setWebhook", {
        "url": url,
        "secret_token": secret,
        "allowed_updates": ["message"],
        "drop_pending_updates": True,
    })


def get_webhook_info(token: str):
    return call(token, "getWebhookInfo", {})
