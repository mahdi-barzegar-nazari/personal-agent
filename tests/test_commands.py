from core.commands import HELP, NO_MODEL, reply_for


def test_ping():
    assert reply_for("/ping") == "pong"
    assert reply_for("/PING@my_bot") == "pong"


def test_status_mentions_webhook_and_no_model():
    out = reply_for("/status")
    assert "webhook" in out and "وصل نیست" in out


def test_help_and_fallback():
    assert reply_for("/help") == HELP
    assert reply_for("/start") == HELP
    assert reply_for("سلام") == NO_MODEL
    assert reply_for("") == NO_MODEL
