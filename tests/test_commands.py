from core.commands import HELP, NO_MODEL, reply_for


def test_ping():
    assert reply_for("/ping", 0, 0) == "pong"
    assert reply_for("/PING@my_bot", 0, 0) == "pong"


def test_status_reports_uptime_and_no_model():
    out = reply_for("/status", 0, 600)
    assert "10 دقیقه" in out and "وصل نیست" in out


def test_help_and_fallback():
    assert reply_for("/help", 0, 0) == HELP
    assert reply_for("/start", 0, 0) == HELP
    assert reply_for("سلام", 0, 0) == NO_MODEL
    assert reply_for("", 0, 0) == NO_MODEL
