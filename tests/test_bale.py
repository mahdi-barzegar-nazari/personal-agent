"""Bale as a second door: same owner and data, its own secret, replies and buttons go back to Bale."""
import io
import json

import app
from core import bale_door, commands, webhook
from core.outgoing import Outgoing
from services import bale, telegram_api, telegram_format
from tests.fakes import OWNER, SECRET, FakeStore

BALE_OWNER, BALE_CHAT = 555, 555
ENV = dict(TELEGRAM_BOT_TOKEN="1:x", OWNER_TELEGRAM_ID=str(OWNER), WEBHOOK_SECRET=SECRET,
           SUPABASE_URL="https://db.test", SUPABASE_SECRET_KEY="k", GROQ_API_KEYS="g")


def message(text="سلام", user=BALE_OWNER, update_id=3, chat_type=None):
    chat = {"id": user}
    if chat_type:
        chat["type"] = chat_type
    return json.dumps({"update_id": update_id, "message": {"from": {"id": user}, "chat": chat, "text": text,
                                                           "message_id": 1}}).encode()


def calls(monkeypatch, fail_on=()):
    made = []

    def fake(token, method, payload, timeout=10, api=None):
        made.append((api or "telegram", method, payload))
        if (api or "telegram") in fail_on:
            raise telegram_api.TelegramError("down")

    monkeypatch.setattr(telegram_api, "call", fake)
    return made


def build(monkeypatch, **extra):
    for key, value in {**ENV, **extra}.items():
        monkeypatch.setenv(key, value)
    deps, problems = app._build_deps()
    assert problems == []
    monkeypatch.setattr(app, "_deps_factory", lambda: (deps, []))
    return deps


def post(body, token):
    seen = {}
    environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/webhook", "QUERY_STRING": f"bale={token}",
               "CONTENT_LENGTH": str(len(body)), "wsgi.input": io.BytesIO(body)}
    app.app(environ, lambda status, headers: seen.update(status=status))
    return seen["status"][:3]


def test_a_bale_message_is_answered_on_bale_under_the_same_owner(monkeypatch):
    made = calls(monkeypatch)
    deps = build(monkeypatch, BALE_BOT_TOKEN="9:y", OWNER_BALE_ID=str(BALE_OWNER))
    asked = []
    deps.bale.store = FakeStore()
    deps.bale.respond = lambda chat_id, text: asked.append((chat_id, bale_door.from_bale.get())) or "جواب"
    token = bale.webhook_token(SECRET)
    assert token != SECRET and post(message(), "wrong") == "403" and made == []
    assert post(message(), token) == "200"
    assert asked == [(BALE_CHAT, True)] and bale_door.from_bale.get() is False
    assert made == [(bale.API, "sendMessage", {"chat_id": BALE_CHAT, "text": "\u200fجواب"})]
    post(message(user=1, update_id=4, chat_type="private"), token)
    assert len(made) == 1  # a stranger gets nothing


def test_without_an_owner_id_bale_only_tells_the_sender_its_id(monkeypatch):
    made = calls(monkeypatch)
    deps = build(monkeypatch, BALE_BOT_TOKEN="9:y")
    assert deps.bale is None
    assert post(message(user=77), bale.webhook_token(SECRET)) == "200"
    assert "77" in made[0][2]["text"] and "OWNER_BALE_ID" in made[0][2]["text"]
    assert post(message(), "wrong") == "403"


def test_bale_is_off_without_a_token(monkeypatch):
    monkeypatch.delenv("BALE_BOT_TOKEN", raising=False)
    deps = build(monkeypatch)
    assert deps.bale is None and post(message(), bale.webhook_token(SECRET)) == "403"


def test_what_the_bot_sends_on_its_own_goes_to_both_and_one_is_enough(monkeypatch):
    made = calls(monkeypatch, fail_on=("telegram",))
    settings = app.Settings.from_env({**ENV, "BALE_BOT_TOKEN": "9:y", "OWNER_BALE_ID": str(BALE_OWNER)})
    _, broadcast = app._delivery(settings)
    broadcast(OWNER, [Outgoing("⏰ آب", [("✅", "t:done:1")])])
    assert [m[0] for m in made] == ["telegram", bale.API]
    assert made[1][2]["chat_id"] == BALE_OWNER and "reply_markup" in made[1][2] and "parse_mode" not in made[1][2]


def test_setup_takes_the_address_from_telegram_and_never_shows_the_secret(monkeypatch):
    made = calls(monkeypatch)
    reply = bale_door.setup("9:y", SECRET, "https://my.app/api/webhook")
    assert reply == bale_door.SETUP_OK
    assert made[0][2]["url"] == f"https://my.app/api/webhook?bale={bale.webhook_token(SECRET)}"
    assert "http" not in bale_door.setup("9:y", SECRET, "")


def test_bale_update_ids_cannot_collide_with_telegrams():
    store = FakeStore()
    wrapped = bale_door.BaleStore(store)
    assert store.claim_update(5) and wrapped.claim_update(5) and not wrapped.claim_update(5)


def test_a_bale_button_press_is_understood():
    body = json.dumps({"update_id": 1, "callback_query": {
        "id": 12, "from": {"id": 5}, "data": "t:done:1", "message": {"message_id": 2, "chat": {"id": 5}}}}).encode()
    pressed, edited = [], []
    deps = webhook.Deps(owner_id=5, webhook_secret="s", store=FakeStore(), send=None, respond=None,
                        press=lambda c, d: pressed.append(d) or "ok", edit=lambda *a: edited.append(a),
                        answer=lambda *a: None)
    assert webhook.handle(deps, bale_door.normalize_update(body), "s") == 200
    assert pressed == ["t:done:1"] and edited == [(5, 2, "ok")]


def test_help_has_copy_buttons_and_the_text_still_arrives_if_they_are_refused(monkeypatch):
    sent = []

    def fake(token, method, payload, timeout=10, api=None):
        sent.append(json.loads(json.dumps(payload)))
        if "reply_markup" in payload:
            raise telegram_api.TelegramError("sendMessage failed: HTTP 400")

    monkeypatch.setattr(telegram_api, "call", fake)
    help_message = [Outgoing(commands.HELP, copies=list(commands.EXAMPLES))]
    for send in (bale.send_reply, telegram_format.send_reply):
        sent.clear()
        send("t", 1, help_message)
        rows = sent[0]["reply_markup"]["inline_keyboard"]
        assert rows[0][0]["copy_text"] == {"text": commands.EXAMPLES[0][1]} and len(rows[0]) == 2
        assert "reply_markup" not in sent[-1] and "/tasks" in sent[-1]["text"]
    assert all(1 <= len(text) <= 256 for _, text in commands.EXAMPLES)


def test_a_source_link_on_bale_shows_only_the_site_name():
    link = telegram_format.LINK.format(label="news.test · 1 دی", url="https://news.test/a_(b)")
    assert bale._plain(f"  🔗 {link}").endswith("🔗 [news.test · 1 دی](https://news.test/a_%28b%29)")
