"""Telegram adapter (pyTelegramBotAPI, long polling). Thin glue only; logic lives in core/."""
import logging
import time

import telebot

from core import auth, commands

log = logging.getLogger("agent.telegram")


def build_bot(token: str, owner_id: int) -> telebot.TeleBot:
    bot = telebot.TeleBot(token, threaded=True)
    started_at = time.time()

    @bot.message_handler(func=lambda m: True, content_types=["text"])
    def on_text(message):
        user_id = message.from_user.id if message.from_user else None
        if not auth.should_handle(user_id, message.chat.type, owner_id):
            log.info("Ignored a message from a non-owner or a non-private chat.")  # never log ids or text
            return
        bot.reply_to(message, commands.reply_for(message.text or "", started_at))

    return bot


def run(bot: telebot.TeleBot) -> None:
    bot.infinity_polling(skip_pending=True, timeout=20, long_polling_timeout=20)
