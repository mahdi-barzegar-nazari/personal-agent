"""Followed topics, and news questions being searched by code."""
from core.agent import AgentResult
from core.assistant import MANY_TOPICS, NOTHING_NEW, TaskAssistant, is_news_question
from core.outgoing import Outgoing
from core.scheduler import Scheduler
from core.web import WebSearch
from tests.fakes import OWNER, ScriptedLLM, ask, say, tool_call
from tests.test_reminders import NOW, TimerTasks
from tests.test_web import RESULT, FakeSearch, model


class Web:
    def __init__(self, fail=False):
        self.questions, self.fail = [], fail

    def run(self, question):
        self.questions.append(question)
        return AgentResult("جواب با لینک", "جواب", True)

    def digest(self, title, query, seen, days=1):
        if self.fail:
            raise RuntimeError("HTTP 429")
        links = [u for u in ["https://a.test/1"] if u not in seen]
        return ("- خبر" if links else ""), links


def assistant(tasks, script, web):
    return TaskAssistant(ScriptedLLM(script), tasks, max_output_tokens=10, today=lambda: NOW.date(),
                         now=lambda: NOW, web=web)


def test_news_questions_are_searched_without_asking_the_model():
    for text in ("از دنیای هوش مصنوعی چه خبر؟", "چه خبر از بازار ارز", "اخبار امروز فناوری", "آخرین خبر المپیک"):
        assert is_news_question(text), text
    for text in ("سلام چه خبر", "ساعت 9 خبرم کن", "قضیه فیثاغورس رو توضیح بده", "از کارهام چه خبر", "از خودت چه خبر", "هوش مصنوعی رو دنبال کن"):
        assert not is_news_question(text), text
    web = Web()
    made = assistant(TimerTasks(), [], web)  # an empty script: any model call would fail
    assert made.handle(1, "از دنیای هوش مصنوعی چه خبر؟", [])[0] == ["جواب با لینک"]
    assert web.questions == ["از دنیای هوش مصنوعی چه خبر؟"]


def follow(tasks, title="هوش مصنوعی", web=None):
    made = assistant(tasks, [ask(tool_call("follow_topic", {"title": title, "query": "AI news"}))], web or Web())
    return made, made.handle(1, "x", [])[0][0]


def test_following_needs_the_button_and_has_no_cap():
    tasks = TimerTasks()
    made, proposal = follow(tasks)
    assert isinstance(proposal, Outgoing) and tasks.topics(1) == [] and "خاموشه" in proposal.text
    assert "دنبالش می‌کنم" in made.press(1, proposal.buttons[0][1]) and len(tasks.topics(1)) == 1
    for number in range(MANY_TOPICS - 1):  # no limit: only a note about the cost from the tenth on
        made, proposal = follow(tasks, f"م{number}")
        assert ("⚠️" in proposal.text and "30 جستجو" in proposal.text) == (number == MANY_TOPICS - 2)
        made.press(1, proposal.buttons[0][1])
    assert len(tasks.topics(1)) == MANY_TOPICS
    made.press(1, "t:unfollow:1")
    assert len(tasks.topics(1)) == MANY_TOPICS - 1

def test_one_topic_per_tick_after_the_brief_only_new_links_and_no_retry_storm():
    tasks = TimerTasks(brief="13:00")
    for title in ("یک", "دو"):
        made, proposal = follow(tasks, title)
        made.press(1, proposal.buttons[0][1])
    sent = []
    timer = Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW, news=made.topic_news,
                      remember=made.remember_links)
    assert [timer.run()["topic"] for _ in range(4)] == [False, True, True, False]
    assert "صبح بخیر" in sent[0] and "📌 یک" in sent[1] and "📌 دو" in sent[2] and len(sent) == 3
    assert tasks.followed[1]["seen"] == ["https://a.test/1"]
    assert NOTHING_NEW in made.topic_news(tasks.topics(1)[0])[0]

    tasks.followed[1]["last_sent"] = None
    failing = assistant(tasks, [], Web(fail=True))
    timer = Scheduler(tasks, lambda c, r, t=None: sent.append(r), OWNER, now=lambda: NOW, news=failing.topic_news,
                      remember=failing.remember_links)
    assert timer.run()["topic"] and "آماده نشد" in sent[-1] and not timer.run()["topic"]


def test_news_of_a_topic_on_request():
    tasks = TimerTasks()
    made, proposal = follow(tasks)
    made.press(1, proposal.buttons[0][1])
    now = assistant(tasks, [ask(tool_call("topic_news", {}))], Web())
    assert now.handle(1, "خبر موضوع‌هام", [])[0] == ["📌 هوش مصنوعی\n- خبر"]


def test_digest_skips_links_already_sent():
    items = [dict(RESULT, url="https://x.test/old"), dict(RESULT, url="https://x.test/new")]
    llm = ScriptedLLM([model("- تازه [1]")])
    text, links = WebSearch(FakeSearch(items), llm, max_output_tokens=10).digest("م", "q", ["https://x.test/old"])
    assert links == ["https://x.test/new"] and "x.test" in text and "old" not in llm.calls[0]["messages"][1]["content"]
    nothing = WebSearch(FakeSearch(items), ScriptedLLM([say("x")]), max_output_tokens=10)
    assert nothing.digest("م", "q", [i["url"] for i in items]) == ("", [])


def test_a_refused_chat_answer_is_searched_instead():
    web = Web()
    made = assistant(TimerTasks(), [say("متأسفم، اما نمی‌توانم در این مورد کمکتان کنم.")], web)
    assert made.handle(1, "کدهای اون دو مدل چی شد؟", [])[0] == ["جواب با لینک"]
    assert is_news_question("کد های دو مدل جمنای سرقت شده؟") and is_news_question("راجب قضیه کریسمس بگو")
