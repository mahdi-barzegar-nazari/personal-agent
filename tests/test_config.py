from config import Settings


def test_valid_env_has_no_problems():
    s = Settings.from_env({"TELEGRAM_BOT_TOKEN": "x", "OWNER_TELEGRAM_ID": " 12345 "})
    assert s.owner_id == 12345 and s.problems() == []


def test_missing_values_are_reported():
    assert len(Settings.from_env({}).problems()) == 2


def test_non_numeric_owner_is_rejected():
    s = Settings.from_env({"TELEGRAM_BOT_TOKEN": "x", "OWNER_TELEGRAM_ID": "@me"})
    assert s.owner_id is None and s.problems()


def test_repr_does_not_leak_token():
    s = Settings.from_env({"TELEGRAM_BOT_TOKEN": "SECRET-TOKEN-VALUE", "OWNER_TELEGRAM_ID": "1"})
    assert "SECRET-TOKEN-VALUE" not in repr(s)


def test_bad_port_falls_back():
    assert Settings.from_env({"PORT": "abc"}).port == 8080
