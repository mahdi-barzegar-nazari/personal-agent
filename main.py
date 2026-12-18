"""Entry point: validate settings, start the health server, run the Telegram bot."""
import logging
import os
import sys

from config import Settings
from utils.log import setup_logging

log = logging.getLogger("agent")


def main() -> int:
    setup_logging()
    settings = Settings.from_env(os.environ)
    problems = settings.problems()
    if problems:
        for problem in problems:
            log.error(problem)
        return 1

    # Imported here so configuration errors are reported before the SDK is loaded.
    from bot.telegram_app import build_bot, run
    from services.health_server import start_in_background

    start_in_background(settings.port)
    bot = build_bot(settings.telegram_token, settings.owner_id)
    log.info("Agent skeleton started: owner-only, no model connected.")
    run(bot)
    return 0


if __name__ == "__main__":
    sys.exit(main())
