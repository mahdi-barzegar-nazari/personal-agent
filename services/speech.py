"""Voice messages to text with Whisper on Groq (stdlib only). The keys take turns, like the chat model."""
import io
import json
import logging
import random
import urllib.error
import urllib.request
import uuid
import wave

log = logging.getLogger("agent.speech")

# The everyday vocabulary of a reminder assistant. Whisper leans towards these words when a sound is unclear (it can
# take «نه» for «نو»). Keep it short: the model accepts only a small prompt.
HINT = ("دستور محاوره‌ای فارسی به دستیار: یادم بنداز، خبرم کن، ساعت هشت، نه، ده، صبح، شب، فردا، شنبه تا جمعه، "
        "امتحان، کلاس، جلسه، هر روز، هر هفته، عوض کن، حذف کن.")

BASE_URL = "https://api.groq.com/openai/v1"
MODELS = ("whisper-large-v3", "whisper-large-v3-turbo")  # the first is more accurate, both are free-tier models
ACCEPTED = ("flac", "mp3", "mp4", "mpeg", "mpga", "m4a", "ogg", "wav", "webm")


class SpeechError(Exception):
    pass


def file_name(file_path: str, mime: str = "") -> str:
    """A name whose extension Whisper accepts (Telegram calls its voice files .oga)."""
    extension = file_path.rsplit(".", 1)[-1].lower() if "." in file_path else mime.rsplit("/", 1)[-1].lower()
    return f"voice.{extension if extension in ACCEPTED else 'ogg'}"


def silence(seconds: float = 0.5) -> bytes:
    """A tiny silent WAV, so /selftest can check transcription without a real recording."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\x00\x00" * int(16000 * seconds))
    return buffer.getvalue()


def _form(fields: dict, name: str, data: bytes):
    boundary = uuid.uuid4().hex
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
             for key, value in fields.items()]
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n'
                 "Content-Type: application/octet-stream\r\n\r\n".encode() + data + b"\r\n")
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


class Transcriber:
    def __init__(self, keys, models=MODELS, base: str = BASE_URL, timeout: float = 40, language: str = "fa"):
        self.keys, self.models, self.base = list(keys), list(models), base
        self.timeout, self.language = timeout, language

    def transcribe(self, data: bytes, name: str) -> str:
        offset, failures = random.randrange(len(self.keys)), []
        for model in self.models:
            for step in range(len(self.keys)):
                index = (offset + step) % len(self.keys)
                body, content_type = _form({"model": model, "language": self.language, "response_format": "json",
                                            "temperature": "0", "prompt": HINT}, name, data)
                request = urllib.request.Request(
                    f"{self.base}/audio/transcriptions", data=body, method="POST",
                    headers={"Authorization": f"Bearer {self.keys[index]}", "Content-Type": content_type,
                             "User-Agent": "personal-agent/0.4"})
                try:
                    with urllib.request.urlopen(request, timeout=self.timeout) as response:
                        text = str(json.loads(response.read(1_000_000))["text"]).strip()
                    return "" if len(text) > 20 and text in HINT else text  # on silence it may just echo the hint
                except urllib.error.HTTPError as exc:
                    failures.append(f"HTTP {exc.code}")
                    if exc.code == 404:
                        break  # this model is gone; try the next one
                    if exc.code not in (401, 403, 429) and exc.code < 500:
                        raise SpeechError(f"HTTP {exc.code}") from None  # the recording itself was refused
                except (urllib.error.URLError, TimeoutError, ValueError, KeyError, TypeError) as exc:
                    failures.append(type(exc).__name__)
                log.warning("Transcription with %s, key %d failed (%s).", model, index + 1, failures[-1])
        raise SpeechError("، ".join(dict.fromkeys(failures)) or "no key")
