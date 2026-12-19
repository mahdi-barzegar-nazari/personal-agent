"""Minimal Telegram Bot API client (stdlib only). Errors never contain the request URL (it holds the token)."""
import json
import urllib.error
import urllib.request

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
        raise TelegramError(f"{method} failed: HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        raise TelegramError(f"{method} failed: {type(exc).__name__}") from None
    if not body.get("ok"):
        raise TelegramError(f"{method} rejected: {body.get('description', 'unknown error')}")
    return body.get("result")


def send_message(token: str, chat_id: int, text: str) -> None:
    call(token, "sendMessage", {"chat_id": chat_id, "text": text})


def set_webhook(token: str, url: str, secret: str):
    return call(token, "setWebhook", {
        "url": url,
        "secret_token": secret,
        "allowed_updates": ["message"],
        "drop_pending_updates": True,
    })


def get_webhook_info(token: str):
    return call(token, "getWebhookInfo", {})
