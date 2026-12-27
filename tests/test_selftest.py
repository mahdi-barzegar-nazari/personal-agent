import time

from core.selftest import SENTINEL_CHAT, SENTINEL_UPDATE, SelfTest
from tests.fakes import FakeMemory, FakeStore, FakeUsage


class FakeLLM:
    def __init__(self, results=None, ids=None, fail=False):
        self.results = results if results is not None else [(1, True, "OK"), (2, True, "OK")]
        self.ids, self.fail = ids if ids is not None else ["openai/gpt-oss-120b", "openai/gpt-oss-20b"], fail

    def check_keys(self):
        if self.fail:
            raise RuntimeError("boom")
        return self.results, self.ids


class FakeReader:
    def __init__(self, results):
        self.results = results

    def check(self):
        return self.results


class RecordingMemory(FakeMemory):
    def __init__(self, **kw):
        super().__init__(**kw)
        self.chat_ids = []
        self.stored = False

    def append_pair(self, chat_id, u, a):
        self.chat_ids.append(chat_id)
        self.stored = True

    def recent(self, chat_id, limit):
        return [{"role": "user", "content": "selftest"}, {"role": "assistant", "content": "selftest"}] if self.stored else []


def make(**kw):
    opts = dict(store=FakeStore(), memory=RecordingMemory(), usage=FakeUsage(), llm=FakeLLM(),
                models=["openai/gpt-oss-120b", "openai/gpt-oss-20b"], reader=None,
                webhook_info=lambda: {"url": "https://x.vercel.app/api/webhook", "pending_update_count": 0})
    opts.update(kw)
    return SelfTest(**opts)


def test_everything_healthy_reports_all_green_and_cleans_up_after_itself():
    memory, store = RecordingMemory(), FakeStore()
    out = make(memory=memory, store=store).run()
    assert "همه‌چیز سالمه" in out and "❌" not in out and "کلید 1" in out and "کلید 2" in out
    assert memory.chat_ids == [SENTINEL_CHAT] and memory.cleared == [SENTINEL_CHAT]  # sentinel chat only, then deleted
    assert store.claimed == [SENTINEL_UPDATE] and store.released == [SENTINEL_UPDATE]
    assert "گیت‌هاب و ایجنت: خاموشه" in out


def test_missing_grant_is_diagnosed_with_a_hint():
    class NoGrant(FakeStore):
        def claim_update(self, update_id):
            raise RuntimeError('HTTP 403: {"code":"42501","message":"permission denied for table x"}')
    out = make(store=NoGrant()).run()
    assert "❌ Supabase، جدول به‌روزرسانی‌ها" in out and "GRANT" in out and "1 مورد مشکل داره" in out


def test_missing_function_or_table_hint_and_memory_cleanup_even_on_read_failure():
    class BrokenRead(RecordingMemory):
        def recent(self, chat_id, limit):
            raise RuntimeError("HTTP 404: PGRST205 could not find the table")
    memory = BrokenRead()
    out = make(memory=memory).run()
    assert "SQL" in out and "❌ Supabase، حافظه‌ی چت" in out and memory.cleared == [SENTINEL_CHAT]


def test_groq_key_failures_and_missing_models_are_listed_without_any_key():
    llm = FakeLLM(results=[(1, False, "HTTP 401"), (2, True, "OK")], ids=["openai/gpt-oss-20b"])
    out = make(llm=llm).run()
    assert "❌ Groq، کلید 1: HTTP 401" in out and "باطل" in out and "✅ Groq، کلید 2: OK" in out
    assert "❌ مدل openai/gpt-oss-120b: نیست" in out and "/models" in out and "✅ مدل openai/gpt-oss-20b: موجوده" in out
    assert "gsk_" not in out
    assert "❌ Groq" in make(llm=FakeLLM(fail=True)).run()


def test_github_results_and_the_read_only_caveat():
    reader = FakeReader([("me/proj", True, "قابل خوندن"), ("me/other", False, "not found (token cannot see this repo)")])
    out = make(reader=reader).run()
    assert "✅ گیت‌هاب، me/proj" in out and "❌ گیت‌هاب، me/other" in out and "فقط‌خواندنی بودن توکن" in out


def test_telegram_webhook_states():
    ok = make().run()
    assert "✅ Telegram webhook: ثبت شده، در صف: 0" in ok
    none = make(webhook_info=lambda: {"url": ""}).run()
    assert "❌ Telegram webhook" in none and "هیچ webhook" in none
    fresh = make(webhook_info=lambda: {"url": "u", "last_error_message": "Wrong response: 500", "last_error_date": time.time() - 60}).run()
    assert "❌ Telegram webhook" in fresh and "500" in fresh
    old = make(webhook_info=lambda: {"url": "u", "last_error_message": "Wrong response: 500", "last_error_date": time.time() - 7200}).run()
    assert "✅ Telegram webhook" in old and "120 دقیقه پیش" in old


def test_counter_failure_is_reported():
    out = make(usage=FakeUsage(fail=True)).run()
    assert "❌ Supabase، شمارنده" in out


def test_selftest_checks_the_task_table_and_that_buttons_are_registered():
    from tests.test_tasks import FakeTasks
    info = {"url": "https://x", "allowed_updates": ["message"]}
    test = SelfTest(None, None, None, None, [], webhook_info=lambda: info, tasks=FakeTasks())
    out = test.run()
    assert "✅ Supabase، کارها" in out and "set_webhook.py" in out
