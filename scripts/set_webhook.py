"""Register (or inspect) the Telegram webhook. Run on your own computer, never on the server.

  python scripts/set_webhook.py https://YOUR-PROJECT.vercel.app/api/webhook
  python scripts/set_webhook.py --info

Reads TELEGRAM_BOT_TOKEN and WEBHOOK_SECRET from environment variables.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import telegram_api  # noqa: E402
from utils.log import redact  # noqa: E402


def main(argv) -> int:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    secret = os.environ.get("WEBHOOK_SECRET", "").strip()
    if len(argv) != 2 or not token:
        print(__doc__)
        return 2
    try:
        if argv[1] == "--info":
            info = telegram_api.get_webhook_info(token)
            print("url:", info.get("url") or "(none)")
            print("pending_update_count:", info.get("pending_update_count"))
            print("last_error_message:", info.get("last_error_message") or "(none)")
            return 0
        if not secret:
            print("WEBHOOK_SECRET is not set.")
            return 2
        if not argv[1].startswith("https://"):
            print("The URL must start with https://")
            return 2
        telegram_api.set_webhook(token, argv[1], secret)
        print("Webhook registered. Pending updates were dropped.")
        return 0
    except telegram_api.TelegramError as exc:
        print("Telegram error:", redact(str(exc)))
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
