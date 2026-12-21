import json

import pytest

from services import telegram_api, telegram_format as fmt
from tests.fakes import StubServer

TABLE = """**ساختار**

| پوشه | توضیح کوتاه |
|------|--------------|
| `api/` | نقطهٔ ورود؛ `webhook.py` پیام‌ها رو می‌گیره. |
| `core/` | منطق اصلی ربات. |

بعد از جدول"""


def test_table_becomes_bullets_without_pipes_header_or_separator():
    out = fmt.normalize(TABLE)
    assert "|" not in out and "------" not in out and "توضیح کوتاه" not in out
    assert "• `api/` — نقطهٔ ورود؛ `webhook.py` پیام‌ها رو می‌گیره." in out and "• `core/` — منطق اصلی ربات." in out
    assert out.startswith("**ساختار**") and out.endswith("بعد از جدول")


def test_lines_that_only_look_like_a_table_row_are_left_alone():
    assert fmt.normalize("| a | b |") == "| a | b |"  # no separator row after it -> not a table


def test_headings_bullets_and_links_are_normalized_but_code_fences_are_untouched():
    out = fmt.normalize("## عنوان **مهم**\n- یک\n* دو\n[سایت](https://x.dev/a)\n```\n- not a bullet\n| a | b |\n```")
    lines = out.split("\n")
    assert lines[0] == "**عنوان مهم**" and lines[1] == "• یک" and lines[2] == "• دو"
    assert lines[3] == "سایت (https://x.dev/a)" and "- not a bullet" in out and "| a | b |" in out


def test_html_has_bold_code_escaping_and_rtl_marks_on_every_text_line():
    html = fmt.render("**تیتر**\nREADME.md رو بخون و a<b && c`x<y`", True)
    first, second = html.split("\n")
    assert first == fmt.RLM + "<b>تیتر</b>"
    assert second.startswith(fmt.RLM + "README.md") and "a&lt;b &amp;&amp; c<code>x&lt;y</code>" in second


def test_code_contents_are_not_styled_and_fences_become_pre_without_rtl_marks():
    html = fmt.render("متن\n```\n**not bold** <tag>\n  indented\n```\nپایان", True)
    assert "<pre>**not bold** &lt;tag&gt;\n  indented</pre>" in html
    assert fmt.RLM + "**" not in html and html.endswith(fmt.RLM + "پایان")
    inline = fmt.render("`**x**`", True)
    assert inline == fmt.RLM + "<code>**x**</code>"


def test_plain_fallback_has_no_markup_but_keeps_direction_marks():
    plain = fmt.render("**تیتر**\n`a.py` رو ببین\n```\ncode\n```", False)
    assert "**" not in plain and "`" not in plain and "<" not in plain
    assert plain == fmt.RLM + "تیتر\n" + fmt.RLM + "a.py رو ببین\ncode"


def test_blank_lines_stay_blank():
    assert fmt.render("الف\n\nب", True) == fmt.RLM + "الف\n\n" + fmt.RLM + "ب"


def test_split_message_respects_the_limit_and_keeps_fences_balanced():
    text = "\n".join(["خط " + str(i) for i in range(400)])
    parts = fmt.split_message(text, limit=500)
    assert len(parts) > 1 and all(len(p) <= 500 for p in parts) and "\n".join(parts) == text
    code = "```\n" + "\n".join(f"line {i}" for i in range(200)) + "\n```"
    for part in fmt.split_message(code, limit=300):
        assert part.count("```") % 2 == 0 and len(part) <= 310
    assert fmt.split_message("x" * 1200, limit=500) == ["x" * 500, "x" * 500, "x" * 200]
    assert fmt.split_message("کوتاه") == ["کوتاه"]


def _telegram(responder):
    stub = StubServer(responder)
    original = telegram_api.API
    telegram_api.API = stub.url
    return stub, original


def test_send_uses_html_then_falls_back_to_plain_when_telegram_cannot_parse():
    attempts = []

    def responder(m, p, h, b):
        body = json.loads(b)
        attempts.append(body)
        if body.get("parse_mode") == "HTML":
            return 400, b'{"ok":false,"description":"Bad Request: can\'t parse entities: Unsupported start tag"}'
        return 200, b'{"ok":true,"result":true}'
    stub, original = _telegram(responder)
    try:
        fmt.send_formatted("123456789:TOKEN", 5, "**سلام** `x`")
        assert attempts[0]["parse_mode"] == "HTML" and "<b>سلام</b>" in attempts[0]["text"]
        assert "parse_mode" not in attempts[1] and attempts[1]["text"] == fmt.RLM + "سلام x"
    finally:
        telegram_api.API = original
        stub.close()


def test_other_telegram_errors_are_not_retried_as_plain_text():
    stub, original = _telegram(lambda m, p, h, b: (403, b'{"ok":false,"description":"Forbidden: bot was blocked"}'))
    try:
        with pytest.raises(telegram_api.TelegramError):
            fmt.send_formatted("123456789:TOKEN", 5, "سلام")
        assert len(stub.requests) == 1
    finally:
        telegram_api.API = original
        stub.close()


def test_long_reply_is_sent_in_parts_and_a_later_failure_does_not_raise():
    calls = []

    def responder(m, p, h, b):
        calls.append(json.loads(b))
        return (200, b'{"ok":true,"result":true}') if len(calls) == 1 else (500, b'{"ok":false,"description":"boom"}')
    stub, original = _telegram(responder)
    try:
        fmt.send_formatted("123456789:TOKEN", 5, "\n".join("خط " + str(i) + " " + "ا" * 60 for i in range(120)))
        assert len(calls) == 2  # part 1 delivered, part 2 failed -> logged and stopped, no exception
    finally:
        telegram_api.API = original
        stub.close()


def test_user_example_end_to_end_has_no_pipes_and_every_line_is_rtl_marked():
    html = fmt.render(fmt.normalize(TABLE), True)
    assert "|" not in html
    assert all(line.startswith(fmt.RLM) for line in html.split("\n") if line.strip())
