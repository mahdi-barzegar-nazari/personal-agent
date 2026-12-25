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
    assert "منتقد: qwen" in out.text and "منتقد تأیید کرد" in out.text and "ایرادهای باز مانده" not in out.text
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


def test_prompts_for_the_three_roles():
    from core.duo import CODER_PROMPT, CRITIC_PROMPT, REVISER_PROMPT
    assert ".env.example" in CODER_PROMPT and "کامل تمومش کن" in CODER_PROMPT and "تغییرها:" not in CODER_PROMPT
    assert "تغییرها:" in REVISER_PROMPT and "شواهد" in REVISER_PROMPT and "ابزاری نداری" in REVISER_PROMPT
    assert "ابزاری نداری" in CRITIC_PROMPT and "شاهدی نبود" in CRITIC_PROMPT and "حداقل دو مورد «چک‌شده:»" in CRITIC_PROMPT
    assert "ایراد:" in CRITIC_PROMPT and "VERDICT: APPROVE" in CRITIC_PROMPT
    for prompt in (CODER_PROMPT, REVISER_PROMPT, CRITIC_PROMPT):
        assert "نساز" not in prompt  # a negative rule once leaked into an answer as its first word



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


class FakeEvidence:
    def __init__(self, text="فهرست و فایل‌ها", labels=("config.py", ".env.example"), error="", missing=(), unknown=()):
        self.result, self.drafts = (text, list(labels), error), []
        self.missing, self.unknown = list(missing), list(unknown)

    def build(self, draft):
        from core.evidence import Evidence
        self.drafts.append(draft)
        text, labels, error = self.result
        return Evidence(text=text, labels=labels, error=error, missing_files=self.missing, unknown_names=self.unknown)


def test_evidence_is_given_to_the_critic_and_then_to_the_reviser():
    revise = result("VERDICT: REVISE\n- ایراد: نسخه‌ی پایتون غلطه\n- چک‌شده: متغیرها")
    coder, reviser, critic = FakeAgent([result("نسخه ۱")]), FakeAgent([result("نسخه ۲")]), FakeAgent([revise, result(APPROVE)])
    duo = Duo(coder, critic, reviser=reviser, evidence=FakeEvidence(), max_rounds=3)
    out = duo.run(1, "هدف")
    assert "فهرست و فایل‌ها" in critic.prompts[0] and "نسخه ۱" in critic.prompts[0]
    assert len(coder.prompts) == 1 and len(reviser.prompts) == 1          # revisions use the tool-free reviser
    assert "فهرست و فایل‌ها" in reviser.prompts[0] and "نسخه‌ی پایتون غلطه" in reviser.prompts[0]
    assert "شواهد دور 1 (جمع‌شده توسط کد): config.py، .env.example" in out.text and out.answer == "نسخه ۲"


def test_evidence_failure_is_reported_and_the_critic_still_runs_without_it():
    from core.duo import NO_EVIDENCE
    critic = FakeAgent([result(APPROVE)])
    duo = Duo(FakeAgent([result("نسخه")]), critic, evidence=FakeEvidence(error="ToolError: boom"), max_rounds=1)
    out = duo.run(1, "هدف")
    assert NO_EVIDENCE in critic.prompts[0] and "جمع‌آوری نشد (ToolError: boom)" in out.text


def test_report_adds_up_tokens_per_role():
    duo, _ = make([AgentResult(text="a", answer="نسخه", ok=True, tokens=3000)],
                  [AgentResult(text="b", answer=APPROVE, ok=True, tokens=1200)])
    assert "توکن مصرفی (طبق گزارش Groq): کدنویس 3000، منتقد 1200، جمع 4200" in duo.run(1, "هدف").text


def test_items_without_bullets_are_counted_and_listed():
    from core.duo import open_issues
    body = "VERDICT: REVISE\nایراد: فایل requirements.txt نیست.\nایراد: GROQ_MODELS اشتباهه.\nچک‌شده: نام SQL درسته.\n**چک شده:** ایمپورت‌ها"
    verdict = parse_verdict(body)
    assert verdict.points == 4
    listed = open_issues(verdict.body)
    assert listed.count("•") == 2 and "requirements.txt" in listed and "چک‌شده" not in listed
    assert parse_verdict("VERDICT: APPROVE\nچک‌شده: الف\nچک‌شده: ب").weak_approval is False


def test_code_checks_reach_both_roles_and_the_report():
    revise = result("VERDICT: REVISE\n- ایراد: یک چیز")
    critic, reviser = FakeAgent([revise, result(APPROVE)]), FakeAgent([result("نسخه ۲")])
    evidence = FakeEvidence(missing=["requirements.txt"], unknown=["GROQ_MODELS"])
    out = Duo(FakeAgent([result("نسخه ۱")]), critic, reviser=reviser, evidence=evidence, max_rounds=2).run(1, "هدف")
    for prompt in (critic.prompts[0], reviser.prompts[0]):
        assert "requirements.txt" in prompt and "GROQ_MODELS" in prompt and "بررسی خودکار کد" in prompt
    assert "با وجود تأیید منتقد" in out.text and "requirements.txt" in out.text and "GROQ_MODELS" in out.text


def test_clean_code_check_is_stated_with_its_limits():
    duo = Duo(FakeAgent([result("نسخه")]), FakeAgent([result(APPROVE)]), evidence=FakeEvidence(), max_rounds=1)
    out = duo.run(1, "هدف")
    assert "✅ بررسی خودکار کد" in out.text and "درستی جمله‌ها چک نشد" in out.text


def test_change_note_is_separated_from_the_deliverable():
    from core.duo import split_changes
    body, note = split_changes("# README\nمتن اصلی و کامل پروژه\n\n---\n\nتغییرها:\n- SUPABASE_KEY اصلاح شد")
    assert body == "# README\nمتن اصلی و کامل پروژه" and note == "- SUPABASE_KEY اصلاح شد"
    assert split_changes("متن بلند و کامل\n**تغییرها**\n- الف") == ("متن بلند و کامل", "- الف")
    assert split_changes("بدون یادداشت") == ("بدون یادداشت", "")
    real_section = "عنوان\nتغییرها:\n" + "- یک تغییر در نسخه‌ها\n" * 20
    assert split_changes(real_section) == (real_section, "")   # most of the text: a real section, left alone


def test_the_change_note_is_neither_reviewed_nor_checked_but_is_shown_as_unverified():
    critic = FakeAgent([result(APPROVE)])
    evidence = FakeEvidence()
    duo = Duo(FakeAgent([result("سند کامل و درست پروژه\nتغییرها:\n- OLD_NAME حذف شد")]), critic, evidence=evidence, max_rounds=1)
    out = duo.run(1, "هدف")
    assert "OLD_NAME" not in critic.prompts[0] and evidence.drafts == ["سند کامل و درست پروژه"]
    assert out.answer == "سند کامل و درست پروژه"
    assert "تغییرها (گفته‌ی خود کدنویس، تأیید نشده):\n- OLD_NAME حذف شد" in out.text
