import json

from core import webhook
from tests.fakes import OWNER, SECRET, FakeStore, Sender, make_deps, update


def test_owner_ping_gets_pong_once():
    sender, store = Sender(), FakeStore()
    assert webhook.handle(make_deps(store, sender), update("/ping", 7), SECRET) == 200
    assert sender.sent == [(999, "pong")] and store.claimed == [7]


def test_wrong_or_missing_secret_is_403_and_does_nothing():
    sender, store = Sender(), FakeStore()
    deps = make_deps(store, sender)
    assert webhook.handle(deps, update(), "wrong") == 403
    assert webhook.handle(deps, update(), None) == 403
    assert sender.sent == [] and store.claimed == []


def test_stranger_is_ignored_before_touching_the_database():
    sender, store = Sender(), FakeStore()
    assert webhook.handle(make_deps(store, sender), update(user=222), SECRET) == 200
    assert sender.sent == [] and store.claimed == []


def test_owner_in_group_is_ignored():
    sender = Sender()
    assert webhook.handle(make_deps(sender=sender), update(chat_type="supergroup"), SECRET) == 200
    assert sender.sent == []


def test_duplicate_update_is_not_answered_twice():
    sender, store = Sender(), FakeStore()
    deps = make_deps(store, sender)
    webhook.handle(deps, update("/ping", 5), SECRET)
    assert webhook.handle(deps, update("/ping", 5), SECRET) == 200
    assert len(sender.sent) == 1


def test_database_failure_is_500_and_sends_nothing():
    sender = Sender()
    assert webhook.handle(make_deps(FakeStore(fail_claim=True), sender), update(), SECRET) == 500
    assert sender.sent == []


def test_send_failure_releases_the_update_so_a_retry_works():
    store = FakeStore()
    assert webhook.handle(make_deps(store, Sender(fail=True)), update(update_id=9), SECRET) == 500
    assert store.released == [9]
    sender = Sender()
    assert webhook.handle(make_deps(store, sender), update(update_id=9), SECRET) == 200
    assert sender.sent == [(999, "pong")]


def test_bad_bodies():
    deps = make_deps()
    assert webhook.handle(deps, b"not json", SECRET) == 400
    assert webhook.handle(deps, b"[1,2]", SECRET) == 400
    assert webhook.handle(deps, b"x" * (webhook.MAX_BODY_BYTES + 1), SECRET) == 413


def test_non_message_updates_are_ignored():
    sender = Sender()
    deps = make_deps(sender=sender)
    assert webhook.handle(deps, json.dumps({"update_id": 1, "edited_message": {}}).encode(), SECRET) == 200
    photo = json.dumps({"update_id": 2, "message": {"from": {"id": OWNER}, "chat": {"id": 1, "type": "private"}}}).encode()
    assert webhook.handle(deps, photo, SECRET) == 200
    assert sender.sent == []


def test_store_failure_reason_is_logged_and_redacted():
    import logging
    from services.store import StoreError
    from utils.log import RedactingFormatter

    lines = []

    class H(logging.Handler):
        def emit(self, record):
            lines.append(RedactingFormatter("%(message)s").format(record))

    logger = logging.getLogger("agent.webhook")
    handler = H()
    logger.addHandler(handler)
    try:
        class Boom(FakeStore):
            def claim_update(self, update_id):
                raise StoreError("HTTP 404: no table sb_secret_ABCDEFGHIJKLMNOP")
        assert webhook.handle(make_deps(Boom(), Sender()), update(), SECRET) == 500
    finally:
        logger.removeHandler(handler)
    assert any("HTTP 404" in l for l in lines) and not any("ABCDEFGHIJKL" in l for l in lines)


def test_respond_failure_sends_a_generic_error_and_does_not_retry():
    def boom(chat_id, text):
        raise RuntimeError("bug")
    sender, store = Sender(), FakeStore()
    assert webhook.handle(make_deps(store, sender, respond=boom), update(update_id=3), SECRET) == 200
    assert sender.sent == [(999, webhook.INTERNAL_ERROR)] and store.released == []
