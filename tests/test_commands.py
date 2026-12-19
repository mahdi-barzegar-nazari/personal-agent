from core.commands import HELP, command_name, reply_for


def test_ping_and_help():
    assert reply_for("/ping") == "pong"
    assert reply_for("/PING@my_bot") == "pong"
    assert reply_for("/help") == HELP and reply_for("/start") == HELP


def test_everything_else_is_not_a_simple_command():
    for text in ("سلام", "", "/status", "/reset", "/nope"):
        assert reply_for(text) is None


def test_command_name():
    assert command_name("/Reset@bot now") == "/reset"
    assert command_name("hello /ping") == ""
    assert command_name("   ") == ""
