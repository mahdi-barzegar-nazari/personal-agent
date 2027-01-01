"""/selftest: checks every connection in one go and says which one is broken and what to do about it.

It only uses sentinel ids (chat 0 and update -1) that real traffic never uses, cleans up after itself, and never
prints a key or token - keys are only ever referred to by their position (key 1, key 2).
"""
import logging
import platform
import time
from datetime import datetime, timezone

log = logging.getLogger("agent.selftest")

SENTINEL_CHAT = 0
SENTINEL_UPDATE = -1
RECENT_ERROR_SECONDS = 600


def _hint(detail: str) -> str:
    low = detail.lower()
    if "42501" in detail or "permission denied" in low:
        return " ← احتمالاً خط GRANT از فایل SQL اجرا نشده"
    if "pgrst205" in low or "pgrst202" in low or "does not exist" in low or "could not find" in low:
        return " ← جدول یا تابع ساخته نشده: فایل SQL مربوطه رو اجرا کن"
    if "http 401" in low:
        return " ← کلید یا توکن اشتباهه یا باطل شده"
    if "http 429" in low:
        return " ← سقف مصرف پر شده؛ بعداً دوباره"
    if "http 403" in low:
        return " ← دسترسی یا فیلتر"
    return ""


class SelfTest:
    def __init__(self, store, memory, usage, llm, models, reader=None, webhook_info=None, tasks=None,
                 timer_owner=None, timer_on=False, bale_check=None, gemini=None, speech=None, youtube=None):
        self.store, self.memory, self.usage, self.llm = store, memory, usage, llm
        self.models, self.reader, self.webhook_info = list(models), reader, webhook_info
        self.tasks, self.timer_owner, self.timer_on = tasks, timer_owner, timer_on
        self.bale_check, self.gemini, self.speech = bale_check, gemini, speech
        self.youtube = youtube

    def run(self) -> str:
        rows = []  # (ok, text)

        def check(name, fn):
            try:
                detail = fn()
                rows.append((True, f"{name}: {detail}" if detail else name))
            except Exception as exc:
                reason = f"{type(exc).__name__}: {str(exc)[:160]}"
                log.error("Self-test '%s' failed (%s)", name, reason)
                rows.append((False, f"{name}: {reason}{_hint(reason)}"))

        check("Supabase، جدول به‌روزرسانی‌ها", self._updates)
        check("Supabase، حافظه‌ی چت", self._messages)
        check("Supabase، شمارنده", self._usage)
        if self.tasks:
            check("Supabase، کارها", self._tasks)
        if self.tasks and self.timer_owner is not None:
            check("زمان‌بندی (یادآور)", self._timer)
        if self.bale_check:
            check("بله", self.bale_check)
        if self.gemini:
            check("Gemini", self._gemini)
        if self.youtube:
            check("یوتیوب", self.youtube)
        if self.speech:
            check("ویس (Whisper)", self.speech)
        self._groq(rows)
        self._github(rows)
        self._telegram(rows, check)

        bad = [text for ok, text in rows if not ok]
        lines = ["🔍 چک اتصال‌ها", ""]
        lines += [("✅ " if ok else "❌ ") + text for ok, text in rows]
        lines += ["", f"پایتون {platform.python_version()}.",
                  f"نتیجه: {'همه‌چیز سالمه' if not bad else str(len(bad)) + ' مورد مشکل داره'} (از {len(rows)} مورد)."]
        if self.reader:
            lines.append("توجه: فقط‌خواندنی بودن توکن گیت‌هاب از بیرون قابل تأیید نیست؛ توی صفحه‌ی توکن چک کن.")
        return "\n".join(lines)

    # ----- Supabase -----
    def _updates(self):
        self.store.claim_update(SENTINEL_UPDATE)   # True, or False if an old test row is still there: both are fine
        self.store.release_update(SENTINEL_UPDATE)
        return "نوشتن و حذف OK"

    def _messages(self):
        self.memory.append_pair(SENTINEL_CHAT, "selftest", "selftest")
        try:
            rows = self.memory.recent(SENTINEL_CHAT, 2)
        finally:
            self.memory.clear(SENTINEL_CHAT)
        if len(rows) < 2:
            raise RuntimeError("چیزی نوشته شد ولی خونده نشد")
        return "نوشتن، خوندن و حذف OK"

    def _usage(self):
        bumped = self.usage.bump(SENTINEL_CHAT)
        today = self.usage.today(SENTINEL_CHAT)
        if bumped < 1 or today < 1:
            raise RuntimeError("شمارنده کار نکرد")
        return "تابع شمارش و خوندن OK"

    def _tasks(self):
        task_id = self.tasks.add_pending(SENTINEL_CHAT, "selftest", None)
        if self.tasks.discard(SENTINEL_CHAT, task_id) is None:
            raise RuntimeError("چیزی نوشته شد ولی حذف نشد")
        self.tasks.open_tasks(SENTINEL_CHAT)  # reads every column, so a missing migration shows up here
        self.tasks.topics(SENTINEL_CHAT)
        self.tasks.latest_links(SENTINEL_CHAT)
        return "نوشتن و حذف OK"

    def _timer(self):
        if not self.timer_on:
            raise RuntimeError("TICK_SECRET تنظیم نشده یا کوتاه‌تر از ۱۶ کاراکتره")
        last = self.tasks.settings(self.timer_owner).get("last_tick")
        if not last:
            raise RuntimeError("هنوز هیچ تیکی نرسیده ← sql/005 رو اجرا کن و مقدار رمز رو چک کن")
        minutes = (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() / 60
        if minutes > 5:
            raise RuntimeError(f"آخرین تیک {int(minutes)} دقیقه پیش بوده")
        return "تیک می‌رسه"

    def _gemini(self):
        message = self.gemini.chat_message([{"role": "user", "content": "Reply with: ok"}], 300)
        return f"جواب داد ({message.get('model', '?')})"

    # ----- Groq -----
    def _groq(self, rows):
        try:
            results, ids = self.llm.check_keys()
        except Exception as exc:
            rows.append((False, f"Groq: {type(exc).__name__}: {str(exc)[:160]}"))
            return
        for number, ok, label in results:
            rows.append((ok, f"Groq، کلید {number}: {label}" + ("" if ok else _hint(label))))
        if not ids:
            return
        for model in self.models:
            ok = model in ids
            rows.append((ok, f"مدل {model}: " + ("موجوده" if ok else "نیست ← /models رو بزن و GROQ_MODEL رو عوض کن")))

    # ----- GitHub -----
    def _github(self, rows):
        if not self.reader:
            rows.append((True, "گیت‌هاب و ایجنت: خاموشه (تنظیم نشده)"))
            return
        try:
            for repo, ok, detail in self.reader.check():
                rows.append((ok, f"گیت‌هاب، {repo}: {detail}" + ("" if ok else _hint(detail))))
        except Exception as exc:
            rows.append((False, f"گیت‌هاب: {type(exc).__name__}"))

    # ----- Telegram -----
    def _telegram(self, rows, check):
        if not self.webhook_info:
            return

        def webhook():
            info = self.webhook_info()
            if not info.get("url"):
                raise RuntimeError("هیچ webhook ثبت نشده")
            allowed = info.get("allowed_updates")
            if self.tasks and allowed and "callback_query" not in allowed:
                raise RuntimeError("دکمه‌ها ثبت نشدن ← scripts/set_webhook.py رو دوباره اجرا کن")
            pending = info.get("pending_update_count", 0)
            text = f"ثبت شده، در صف: {pending}"
            message, when = info.get("last_error_message"), info.get("last_error_date")
            if message:
                age = (time.time() - when) / 60 if isinstance(when, (int, float)) else None
                recent = age is not None and age * 60 < RECENT_ERROR_SECONDS
                text += f"، آخرین خطای تلگرام: {str(message)[:120]}" + (f" ({int(age)} دقیقه پیش)" if age is not None else "")
                if recent:
                    raise RuntimeError(text)
            return text
        check("Telegram webhook", webhook)
