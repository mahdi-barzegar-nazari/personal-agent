"""A voice message: fetch the file from the messenger it came from and turn it into text."""
from services import speech, telegram_api

MAX_BYTES = 20 * 1024 * 1024  # Telegram does not hand bots anything larger
HEARD = "🎙 شنیدم: «{text}»"
NOTHING_HEARD = "تو این ویس چیزی نشنیدم. دوباره بفرست."
TOO_BIG = "این ویس از 20 مگابایت بزرگ‌تره و نمی‌تونم بگیرمش."
FAILED = "نتونستم ویس رو به متن تبدیل کنم ({reason}). دوباره بفرست یا بنویس."


class VoiceError(Exception):
    """The message is meant for the owner."""


def make_listener(token: str, transcriber, api: str = None):
    def listen(voice: dict) -> str:
        if int(voice.get("file_size") or 0) > MAX_BYTES:
            raise VoiceError(TOO_BIG)
        try:
            found = telegram_api.call(token, "getFile", {"file_id": voice["file_id"]}, api=api)
            path = found["file_path"]
            data = telegram_api.download(token, path, MAX_BYTES, api=api)
            text = transcriber.transcribe(data, speech.file_name(path, str(voice.get("mime_type") or "")))
        except (telegram_api.TelegramError, speech.SpeechError, KeyError, TypeError) as exc:
            raise VoiceError(FAILED.format(reason=str(exc)[:160])) from None
        if not text:
            raise VoiceError(NOTHING_HEARD)
        return text

    return listen
