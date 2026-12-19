from config import Settings

GOOD = {
    "TELEGRAM_BOT_TOKEN": "x",
    "OWNER_TELEGRAM_ID": " 12345 ",
    "WEBHOOK_SECRET": "a" * 32,
    "SUPABASE_URL": "https://abc.supabase.co/",
    "SUPABASE_SECRET_KEY": "sb_secret_xxx",
}


def test_valid_env_has_no_problems():
    s = Settings.from_env(GOOD)
    assert s.owner_id == 12345 and s.problems() == []
    assert s.supabase_url == "https://abc.supabase.co"  # trailing slash removed


def test_missing_values_are_reported():
    assert len(Settings.from_env({}).problems()) == 5


def test_non_numeric_owner_is_rejected():
    s = Settings.from_env({**GOOD, "OWNER_TELEGRAM_ID": "@me"})
    assert s.owner_id is None and any("OWNER" in p for p in s.problems())


def test_weak_or_invalid_webhook_secret_is_rejected():
    assert any("WEBHOOK_SECRET" in p for p in Settings.from_env({**GOOD, "WEBHOOK_SECRET": "short"}).problems())
    assert any("WEBHOOK_SECRET" in p for p in Settings.from_env({**GOOD, "WEBHOOK_SECRET": "a b" * 10}).problems())


def test_supabase_url_must_be_https():
    assert any("SUPABASE_URL" in p for p in Settings.from_env({**GOOD, "SUPABASE_URL": "http://x"}).problems())


def test_repr_and_problems_do_not_leak_secrets():
    s = Settings.from_env({**GOOD, "TELEGRAM_BOT_TOKEN": "SECRET-TOKEN-VALUE", "WEBHOOK_SECRET": "SECRET-WEBHOOK-VALUE"})
    assert "SECRET-TOKEN-VALUE" not in repr(s) and "SECRET-WEBHOOK-VALUE" not in repr(s)
    assert "sb_secret_xxx" not in repr(s)
    assert all("SECRET" not in p for p in s.problems())
