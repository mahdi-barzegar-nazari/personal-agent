from core.agent import Agent, AgentResult
from core.duo import Duo, parse_verdict
from core.tools import NoTools
from tests.fakes import ScriptedLLM, say


def result(answer, ok=True, models=("m",), events=()):
    return AgentResult(text=answer, answer=answer if ok else "", ok=ok, events=list(events), models=list(models), steps=1)


class FakeAgent:
    """Stands in for an Agent: plays prepared results and records the prompts it was given."""

    def __init__(self, script):
        self.script, self.prompts = list(script), []

    def run(self, chat_id, prompt):
        self.prompts.append(prompt)
        return self.script.pop(0)


APPROVE = "VERDICT: APPROVE\n- بخش نصب رو با README چک کردم و درسته.\n- دستورها با کد مطابقت دارن."


def make(coder, critic, **kw):
    notices = []
    opts = dict(max_rounds=3, notify=lambda c, t: notices.append(t))
    opts.update(kw)
    return Duo(FakeAgent(coder), FakeAgent(critic), **opts), notices


def test_parse_verdict_variants():
    v = parse_verdict("VERDICT: REVISE\n- ایراد یک\n- ایراد دو\n3. ایراد سه")
    assert (v.verdict, v.valid, v.points) == ("REVISE", True, 3) and v.body.startswith("- ایراد یک")
    assert parse_verdict("**VERDICT: approve**\n- الف\n- ب").verdict == "APPROVE"
    assert parse_verdict("verdict:   **APPROVE**").weak_approval          # no evidence points
    bad = parse_verdict("همه‌چیز عالیه!")
    assert (bad.verdict, bad.valid) == ("REVISE", False)                   # no format -> never counts as approval
    assert not parse_verdict(APPROVE).weak_approval


def test_approval_in_round_one_stops_and_report_names_models_and_tools():
    duo, notices = make([result("پیش‌نویس اول", models=["big"], events=[(True, "list_files r"), (False, "read_file r:x")])],
                        [result(APPROVE, models=["qwen"], events=[(True, "read_file r:README.md")])])
    out = duo.run(1, "هدف")
    assert out.ok and out.answer == "پیش‌نویس اول" and out.text.startswith("پیش‌نویس اول")
    assert "1 نوبت کدنویس، 1 نوبت منتقد" in out.text and "کدنویس: big (1 از 2 ابزار موفق)" in out.text
    assert "منتقد: qwen (1 از 1 ابزار موفق)" in out.text and "منتقد تأیید کرد" in out.text and "ایرادهای باز مانده" not in out.text
    assert "نمی‌تونم کد رو اجرا کنم" in out.text and any("شروع شد" in n for n in notices)


def test_revision_round_feeds_critique_and_draft_back_to_the_coder():
    duo, _ = make([result("نسخه ۱"), result("نسخه ۲")],
                  [result("VERDICT: REVISE\n- عنوان اشتباهه: «X» در خط ۳\n- نصب ناقصه"), result(APPROVE)])
    out = duo.run(1, "هدف")
    coder_prompts = duo.coder.prompts
    assert coder_prompts[0] == "هدف" and "نسخه ۱" in coder_prompts[1] and "عنوان اشتباهه" in coder_prompts[1]
    assert "نسخه ۲" in duo.critic.prompts[1]
    assert out.answer == "نسخه ۲" and "دور 1: منتقد گفت «اصلاح بشه» (2 مورد)" in out.text and "دور 2: منتقد گفت «تأیید»" in out.text


def test_round_limit_returns_last_draft_with_open_issues_and_a_clear_warning():
    revise = lambda n: result(f"VERDICT: REVISE\n- مشکل شماره {n}\n- مشکل دیگه")  # noqa: E731
    duo, _ = make([result("a"), result("b")], [revise(1), revise(2)], max_rounds=2)
    out = duo.run(1, "هدف")
    assert out.ok and out.answer == "b" and "ایرادهای باز مانده" in out.text and "مشکل شماره 2" in out.text
    assert "تأیید نگرفت (round limit)" in out.text


def test_weak_approval_is_flagged_not_trusted_blindly():
    duo, _ = make([result("a")], [result("VERDICT: APPROVE")])
    assert "شاهد کافی نداشت" in duo.run(1, "هدف").text


def test_unstructured_critique_counts_as_revise_and_is_still_passed_on():
    duo, _ = make([result("a"), result("b")], [result("به نظرم خوبه ولی عنوانش ضعیفه"), result(APPROVE)])
    out = duo.run(1, "هدف")
    assert "قالب نقد نامعتبر" in out.text and "عنوانش ضعیفه" in duo.coder.prompts[1]


def test_coder_failure_in_round_one_reports_failure_but_in_later_rounds_keeps_the_last_draft():
    duo, _ = make([result("", ok=False)], [])
    first = duo.run(1, "هدف")
    assert not first.ok and "کدنویس جواب نداد" in first.text
    duo2, _ = make([result("نسخه ۱"), result("", ok=False)], [result("VERDICT: REVISE\n- الف\n- ب")])
    later = duo2.run(1, "هدف")
    assert later.ok and later.answer == "نسخه ۱" and "coder failed" in later.text


def test_critic_failure_keeps_the_draft_and_says_the_review_is_missing():
    duo, _ = make([result("پیش‌نویس")], [result("", ok=False)])
    out = duo.run(1, "هدف")
    assert out.ok and out.answer == "پیش‌نویس" and "منتقد جواب نداد" in out.text and "این نسخه نقد نشد (critic failed)" in out.text


def test_time_limit_stops_before_the_next_step():
    duo, _ = make([], [], deadline=-1)
    out = duo.run(1, "هدف")
    assert not out.ok and out.answer == "" and "زمان تموم شد" in out.text and "0 نوبت کدنویس" in out.text


def test_notice_failures_do_not_break_the_run():
    def boom(chat_id, text):
        raise RuntimeError("telegram down")
    duo, _ = make([result("a")], [result(APPROVE)], notify=boom)
    assert duo.run(1, "هدف").ok


def test_real_agents_work_without_any_tools_and_use_their_own_prompts():
    coder_llm = ScriptedLLM([say("پیش‌نویس بدون ابزار")])
    critic_llm = ScriptedLLM([say(APPROVE)])
    coder = Agent(coder_llm, NoTools(), max_steps=2, max_output_tokens=100, system_prompt="PROMPT-CODER")
    critic = Agent(critic_llm, NoTools(), max_steps=2, max_output_tokens=100, system_prompt="PROMPT-CRITIC")
    out = Duo(coder, critic, max_rounds=2).run(1, "هدف")
    assert out.ok and out.answer == "پیش‌نویس بدون ابزار" and "منتقد تأیید کرد" in out.text
    assert coder_llm.calls[0]["messages"][0]["content"] == "PROMPT-CODER" and coder_llm.calls[0]["tools"] == []
    assert critic_llm.calls[0]["messages"][0]["content"] == "PROMPT-CRITIC"


def test_critic_failure_shows_the_reason_and_says_the_draft_was_not_reviewed():
    failed = AgentResult(text="ایجنت وسط کار به مشکل خورد: qwen: HTTP 413 request too large\n\n—\nگزارش", answer="", ok=False)
    duo, _ = make([result("پیش‌نویس")], [failed])
    out = duo.run(1, "هدف")
    assert "منتقد جواب نداد (ایجنت وسط کار به مشکل خورد: qwen: HTTP 413 request too large)" in out.text
    assert "این نسخه نقد نشد (critic failed)" in out.text and "ایرادهای باز مانده زیرشه" not in out.text


def test_truncated_coder_draft_is_flagged():
    cut = AgentResult(text="a", answer="نیمه", ok=True, truncated=True)
    duo, _ = make([cut], [result(APPROVE)])
    assert "ممکنه ناقص بریده شده باشه" in duo.run(1, "هدف").text


def test_prompts_point_to_real_files_for_names_and_commands():
    from core.duo import CODER_PROMPT, CRITIC_PROMPT
    assert ".env.example" in CODER_PROMPT and "کامل تمومش کن" in CODER_PROMPT and "نساز" not in CODER_PROMPT
    assert "حداکثر ۴ فایل" in CRITIC_PROMPT and "حکم بده" in CRITIC_PROMPT and "ایراد:" in CRITIC_PROMPT and "چک‌شده:" in CRITIC_PROMPT


def test_open_issues_keeps_only_real_problems_and_whole_items():
    from core.duo import open_issues
    body = ("- چک‌شده: نصب درسته\n- ایراد: هدر اشتباهه؛ در app.py نوشته X-Telegram-Bot-Api-Secret-Token\n"
            "- **ایراد:** gunicorn نصب نیست\n- چک‌شده: دستورها کامله")
    out = open_issues(body)
    assert "هدر اشتباهه" in out and "gunicorn نصب نیست" in out and "چک‌شده" not in out and out.count("•") == 2


def test_open_issues_never_cuts_mid_item_and_says_how_many_did_not_fit():
    from core.duo import open_issues
    body = "\n".join(f"- ایراد: مورد شماره {i} " + "الف" * 80 for i in range(10))
    out = open_issues(body, limit=400)
    assert "(+" in out and "مورد دیگه هم بود" in out
    shown = [line for line in out.split("\n") if line.startswith("•")]
    assert shown and all(line.rstrip().endswith("الف") for line in shown)   # every shown item is complete


def test_open_issues_fallbacks_when_the_critic_ignored_the_labels():
    from core.duo import open_issues
    assert "مشکل یک" in open_issues("- مشکل یک\n- مشکل دو") and "مشکل دو" in open_issues("- مشکل یک\n- مشکل دو")
    assert open_issues("فقط یک جمله‌ی بدون فهرست") == "• فقط یک جمله‌ی بدون فهرست"


def test_unresolved_output_lists_only_issues_and_long_input_is_clipped_with_a_marker():
    critic = result("VERDICT: REVISE\n- چک‌شده: الف\n- ایراد: مشکل واقعی")
    duo, _ = make([result("ن" * 6000)], [critic], max_rounds=1)
    out = duo.run(1, "هدف")
    assert "مشکل واقعی" in out.text and "چک‌شده: الف" not in out.text
    assert "بقیه برای این مرحله بریده شد" in duo.critic.prompts[0]   # the critic was told the draft was clipped


def test_long_draft_in_the_output_is_cut_with_a_note():
    duo, _ = make([result("پ" * 12000)], [result(APPROVE)])
    out = duo.run(1, "هدف")
    assert "بقیه‌ی نسخه به‌خاطر طولانی بودن بریده شد" in out.text and len(out.answer) <= 9000
