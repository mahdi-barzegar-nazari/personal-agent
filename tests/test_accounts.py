"""Several accounts of the one owner: all are answered, all share the data stored under the first."""
import io
import json

import app
from config import Settings
from core import bale_door
from tests.fakes import FakeStore
from tests.test_bale import ENV


def test_ids_are_a_comma_list_and_a_typo_closes_the_door():
    settings = Settings.from_env({**ENV, "OWNER_TELEGRAM_ID": "11, 22،33", "OWNER_BALE_ID": "5,6"})
    assert settings.owner_id == 11 and settings.owner_ids == (11, 22, 33)
    assert settings.bale_owner == 5 and settings.bale_owners == (5, 6) and settings.problems() == []
    bad = Settings.from_env({**ENV, "OWNER_TELEGRAM_ID": "11,abc"})
    assert bad.owner_ids == () and bad.problems()
    assert Settings.from_env({**ENV, "OWNER_TELEGRAM_ID": "7"}).owner_ids == (7,)


def test_a_second_account_is_answered_in_its_own_chat_with_the_same_data(monkeypatch):
    for key, value in {**ENV, "OWNER_TELEGRAM_ID": "11,22"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv("BALE_BOT_TOKEN", raising=False)
    deps, problems = app._build_deps()
    assert problems == []
    seen, sent = [], []
    responder = deps.respond.__closure__
    assert responder is not None
    deps.store, deps.send = FakeStore(), lambda chat, reply: sent.append(chat)
    import core.chat
    monkeypatch.setattr(core.chat.Responder, "respond",
                        lambda self, chat, text: seen.append((chat, bale_door.asking.get())) or "ok")
    monkeypatch.setattr(app, "_deps_factory", lambda: (deps, []))
    for number, user in enumerate((11, 22, 33), 1):
        body = json.dumps({"update_id": number, "message": {"from": {"id": user}, "chat": {"id": user, "type": "private"},
                                                           "text": "x"}}).encode()
        environ = {"REQUEST_METHOD": "POST", "PATH_INFO": "/api/webhook", "CONTENT_LENGTH": str(len(body)),
                   "wsgi.input": io.BytesIO(body), "HTTP_X_TELEGRAM_BOT_API_SECRET_TOKEN": ENV["WEBHOOK_SECRET"]}
        app.app(environ, lambda *a: None)
    assert seen == [(11, 11), (11, 22)] and sent == [11, 22]  # the stranger gets nothing
