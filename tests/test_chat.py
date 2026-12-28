from core import chat
from core.chat import Responder
from core.agent import AgentResult
from tests.fakes import FakeLLM, FakeMemory, FakeUsage


def make(llm=None, memory=None, usage=None, **kw):
    llm, memory, usage = llm or FakeLLM(), memory or FakeMemory(), usage or FakeUsage()
    opts = dict(model_name="test-model", key_count=2, daily_limit=3, daily_warn=0, history_messages=10,
                max_output_tokens=200)
    opts.update(kw)
    return Responder(llm, memory, usage, **opts), llm, memory, usage


class FakeAgent:
    def __init__(self, result=None):
        self.result, self.goals = result or AgentResult("پاسخ ایجنت\n—\nگزارش", "پاسخ ایجنت", True), []

    def run(self, chat_id, goal):
        self.goals.append(goal)
        return self.result

    def describe(self):
        return "owner/repo (حداکثر 6 مرحله)"


def test_simple_commands_never_touch_the_model_or_counter():
    r, llm, _, usage = make()
    assert r.respond(1, "/ping") == "pong"
    assert "/reset" in r.respond(1, "/help")[0].text
    assert r.respond(1, "/nope") == chat.commands.UNKNOWN
    assert llm.calls == [] and usage.n == 0


def test_normal_message_sends_system_history_and_user_then_saves():
    history = [{"role": "user", "content": "قبلی"}, {"role": "assistant", "content": "جواب قبلی"}]
    r, llm, memory, usage = make(memory=FakeMemory(history))
    assert r.respond(5, "سلام") == "جواب مدل"
    messages, max_tokens = llm.calls[0]
    assert messages[0]["role"] == "system" and messages[1:3] == history
    assert messages[-1] == {"role": "user", "content": "سلام"} and max_tokens == 200
    assert memory.saved == [(5, "سلام", "جواب مدل")] and usage.n == 1


def test_hard_safety_cap_still_blocks_the_model_call():
    r, llm, memory, _ = make(usage=FakeUsage(start=3))  # the next bump returns 4 > limit 3
    assert r.respond(1, "سلام") == chat.LIMIT_REACHED.format(n=3)
    assert llm.calls == [] and memory.saved == []


def test_counter_failure_does_not_block_the_owner():
    r, llm, memory, _ = make(usage=FakeUsage(fail=True))
    assert r.respond(1, "سلام") == "جواب مدل" and len(llm.calls) == 1 and len(memory.saved) == 1


def test_soft_warning_is_only_appended_not_blocking_and_not_remembered():
    r, _, memory, _ = make(usage=FakeUsage(start=4), daily_limit=100, daily_warn=5)  # next count = 5 = threshold
    out = r.respond(1, "سلام")
    assert out.startswith("جواب مدل") and "⚠️" in out and "5" in out
    assert memory.saved[0][2] == "جواب مدل"  # the warning is not stored as part of the conversation


def test_warning_repeats_only_every_n_messages():
    r, *_ = make(usage=FakeUsage(start=5), daily_limit=1000, daily_warn=5)  # counts 6.. -> no warning until 5+25
    assert "⚠️" not in r.respond(1, "a")
    r2, *_ = make(usage=FakeUsage(start=5 + chat.WARN_EVERY - 1), daily_limit=1000, daily_warn=5)
    assert "⚠️" in r2.respond(1, "a")


def test_no_warning_when_disabled_or_below_threshold():
    r, *_ = make(usage=FakeUsage(start=10), daily_limit=1000, daily_warn=0)
    assert "⚠️" not in r.respond(1, "a")
    r2, *_ = make(usage=FakeUsage(start=0), daily_limit=1000, daily_warn=50)
    assert "⚠️" not in r2.respond(1, "a")


def test_model_failure_gives_honest_message_with_reason_and_saves_nothing():
    r, _, memory, _ = make(llm=FakeLLM(fail=True))
    out = r.respond(1, "سلام")
    assert "HTTP 429" in out and "/models" in out and memory.saved == []


def test_models_command_lists_ids_and_reports_failures():
    r, *_ = make(llm=FakeLLM(models=["openai/gpt-oss-120b", "qwen/qwen3.6-27b"]))
    out = r.respond(1, "/models")
    assert "openai/gpt-oss-120b" in out and "qwen/qwen3.6-27b" in out and "GROQ_MODEL" in out
    r2, *_ = make(llm=FakeLLM(fail_models=True))
    assert "HTTP 401" in r2.respond(1, "/models")
    r3, *_ = make(llm=FakeLLM(models=[]))
    assert chat.MODELS_FAILED.format(reason="لیست خالی بود") == r3.respond(1, "/models")


def test_memory_read_failure_still_answers_without_saving():
    r, llm, memory, _ = make(memory=FakeMemory(fail_read=True))
    assert r.respond(1, "سلام") == "جواب مدل"
    assert len(llm.calls[0][0]) == 2 and memory.saved == []  # system + user only


def test_memory_write_failure_still_returns_the_answer():
    r, _, _, _ = make(memory=FakeMemory(fail_write=True))
    assert r.respond(1, "سلام") == "جواب مدل"


def test_overlong_input_is_rejected_before_counting():
    r, llm, _, usage = make(max_input_chars=10)
    assert r.respond(1, "x" * 11) == chat.TOO_LONG.format(n=10)
    assert llm.calls == [] and usage.n == 0


def test_reply_is_truncated_to_the_telegram_safe_size():
    r, _, memory, _ = make(llm=FakeLLM(reply="ا" * 5000))
    assert len(r.respond(1, "سلام")) == chat.MAX_REPLY_CHARS
    assert len(memory.saved[0][2]) == chat.MAX_REPLY_CHARS


def test_reset_and_its_failure():
    r, _, memory, _ = make()
    assert r.respond(8, "/reset") == chat.RESET_DONE and memory.cleared == [8]
    r2, *_ = make(memory=FakeMemory(fail_clear=True))
    assert r2.respond(8, "/reset") == chat.RESET_FAILED


def test_status_shows_model_usage_and_survives_counter_failure():
    r, *_ = make(usage=FakeUsage(start=2))
    out = r.respond(1, "/status")
    assert "test-model" in out and "2 پیام" in out and "سقف ایمنی 3" in out and "2 کلید" in out
    r2, *_ = make(usage=FakeUsage(fail=True))
    assert "نامشخص" in r2.respond(1, "/status")


def test_system_prompt_states_the_no_tools_honesty_rule():
    assert "انجام دادم" in chat.SYSTEM_PROMPT and "ابزار" in chat.SYSTEM_PROMPT


def test_agent_command_runs_the_agent_counts_usage_and_remembers_only_the_answer():
    agent = FakeAgent()
    r, llm, memory, usage = make(agent=agent)
    out = r.respond(4, "/agent ساختار ریپو رو بگو")
    assert out == "پاسخ ایجنت\n—\nگزارش" and agent.goals == ["ساختار ریپو رو بگو"]
    assert memory.saved == [(4, "/agent ساختار ریپو رو بگو", "پاسخ ایجنت")] and usage.n == 1 and llm.calls == []


def test_agent_failures_are_not_remembered_and_empty_goal_is_rejected():
    failing = FakeAgent(AgentResult("ایجنت وسط کار به مشکل خورد", "", False))
    r, _, memory, _ = make(agent=failing)
    assert "مشکل خورد" in r.respond(1, "/agent کاری")
    assert memory.saved == []
    r2, *_ = make(agent=FakeAgent())
    assert r2.respond(1, "/agent") == chat.AGENT_USAGE and r2.respond(1, "/agent   ") == chat.AGENT_USAGE


def test_agent_is_off_without_github_settings_and_status_says_so():
    r, *_ = make()
    assert r.respond(1, "/agent هدف") == chat.AGENT_OFF
    assert "ایجنت: خاموش" in r.respond(1, "/status")
    r2, *_ = make(agent=FakeAgent())
    assert "owner/repo" in r2.respond(1, "/status")


def test_agent_respects_the_hard_cap_and_the_soft_warning():
    agent = FakeAgent()
    r, *_ = make(agent=agent, usage=FakeUsage(start=3))
    assert r.respond(1, "/agent هدف") == chat.LIMIT_REACHED.format(n=3) and agent.goals == []
    r2, *_ = make(agent=FakeAgent(), usage=FakeUsage(start=4), daily_limit=100, daily_warn=5)
    assert "⚠️" in r2.respond(1, "/agent هدف")


def test_format_rule_is_phrased_positively():
    # A negative rule ("don't make tables/headings") made the model echo its last word, "نساز", as the first line
    # of an answer. The rule must say what to do, and must not contain the word that leaked.
    from core.agent import SYSTEM_PROMPT as AGENT_PROMPT
    for prompt in (chat.SYSTEM_PROMPT, AGENT_PROMPT):
        assert "فهرست" in prompt and "بک‌تیک" in prompt and "نساز" not in prompt and "جدول" not in prompt


def test_selftest_command_and_plain_chat_honesty_rules():
    class Fake:
        def run(self):
            return "نتیجه‌ی چک"
    r, *_ = make(selftest=Fake())
    assert r.respond(1, "/selftest") == "نتیجه‌ی چک"
    r2, *_ = make()
    assert r2.respond(1, "/selftest") == chat.SELFTEST_OFF
    assert "/agent" in chat.SYSTEM_PROMPT and "گفتگوی قبلی" in chat.SYSTEM_PROMPT
    assert "/selftest" in r.respond(1, "/help")[0].text


def test_duo_command_runs_counts_usage_and_remembers_only_the_final_draft():
    class FakeDuo:
        def __init__(self):
            self.goals = []

        def run(self, chat_id, goal):
            self.goals.append(goal)
            return AgentResult("نسخه نهایی\n—\nگزارش", "نسخه نهایی", True)

        def describe(self):
            return "حداکثر 3 دور"
    duo = FakeDuo()
    r, _, memory, usage = make(duo=duo)
    assert r.respond(3, "/duo README بنویس") == "نسخه نهایی\n—\nگزارش" and duo.goals == ["README بنویس"]
    assert memory.saved == [(3, "/duo README بنویس", "نسخه نهایی")] and usage.n == 1
    assert r.respond(3, "/duo") == chat.DUO_USAGE
    assert "دوئو: حداکثر 3 دور" in r.respond(3, "/status")
    r2, *_ = make()
    assert r2.respond(3, "/duo x") == chat.DUO_OFF and "دوئو: خاموش" in r2.respond(3, "/status")
    r3, *_ = make(duo=FakeDuo(), usage=FakeUsage(start=3))
    assert r3.respond(3, "/duo x") == chat.LIMIT_REACHED.format(n=3)


def test_rtl_command_echoes_the_text_without_calling_the_model_or_counter():
    r, llm, _, usage = make()
    assert r.respond(1, "/rtl README.md رو بخون") == "README.md رو بخون"
    assert r.respond(1, "/rtl") == chat.RTL_USAGE and llm.calls == [] and usage.n == 0


def test_long_agent_answers_are_stored_shortened_but_sent_in_full():
    long_answer = "ا" * 8000
    agent = FakeAgent(AgentResult(long_answer + "\n—\nگزارش", long_answer, True))
    r, _, memory, _ = make(agent=agent)
    out = r.respond(1, "/agent هدف")
    assert long_answer in out and len(memory.saved[0][2]) == chat.MEMORY_ANSWER_CHARS
