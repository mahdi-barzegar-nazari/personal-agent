from config import Settings

GOOD = {
    "TELEGRAM_BOT_TOKEN": "x",
    "OWNER_TELEGRAM_ID": " 12345 ",
    "WEBHOOK_SECRET": "a" * 32,
    "SUPABASE_URL": "https://abc.supabase.co/",
    "SUPABASE_SECRET_KEY": "sb_secret_xxx",
    "GROQ_API_KEYS": "gsk_one, gsk_two",
}


def test_valid_env_has_no_problems():
    s = Settings.from_env(GOOD)
    assert s.owner_id == 12345 and s.problems() == []
    assert s.supabase_url == "https://abc.supabase.co"  # trailing slash removed


def test_missing_values_are_reported():
    assert len(Settings.from_env({}).problems()) == 6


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


def test_groq_keys_are_merged_deduplicated_and_ordered():
    s = Settings.from_env({**GOOD, "GROQ_API_KEYS": " a , b,,a", "GROQ_API_KEY": "c"})
    assert s.groq_keys == ("a", "b", "c")
    assert Settings.from_env({**GOOD, "GROQ_API_KEYS": "", "GROQ_API_KEY": "solo"}).groq_keys == ("solo",)


def test_missing_groq_key_is_a_problem():
    assert any("GROQ" in p for p in Settings.from_env({**GOOD, "GROQ_API_KEYS": ""}).problems())


def test_numeric_options_have_safe_defaults():
    s = Settings.from_env({**GOOD, "DAILY_LIMIT": "abc", "MAX_OUTPUT_TOKENS": "99999", "HISTORY_MESSAGES": "-3"})
    assert (s.daily_limit, s.max_output_tokens, s.history_messages) == (2000, 1000, 10) and s.daily_warn == 400
    s = Settings.from_env({**GOOD, "DAILY_LIMIT": "20", "DAILY_WARN": "0", "GROQ_MODEL": " custom-model "})
    assert s.daily_limit == 20 and s.daily_warn == 0 and s.groq_models == ("custom-model",)


def test_groq_keys_do_not_leak_in_repr():
    assert "gsk_one" not in repr(Settings.from_env(GOOD))


def test_models_default_and_comma_separated_fallbacks():
    from config import DEFAULT_MODELS
    assert Settings.from_env(GOOD).groq_models == DEFAULT_MODELS
    assert "llama-3.3-70b-versatile" not in DEFAULT_MODELS  # retired by Groq on 2026-08-16
    assert Settings.from_env({**GOOD, "GROQ_MODEL": "a/one, b/two"}).groq_models == ("a/one", "b/two")


def test_agent_settings_enable_together_and_are_validated():
    s = Settings.from_env({**GOOD, "GITHUB_TOKEN": "t", "GITHUB_REPOS": "me/proj, me/two", "AGENT_MAX_STEPS": "4"})
    assert s.agent_enabled and s.github_repos == ("me/proj", "me/two") and s.agent_max_steps == 4 and s.problems() == []
    assert not Settings.from_env(GOOD).agent_enabled and Settings.from_env(GOOD).problems() == []
    assert any("together" in p for p in Settings.from_env({**GOOD, "GITHUB_TOKEN": "t"}).problems())
    assert any("together" in p for p in Settings.from_env({**GOOD, "GITHUB_REPOS": "me/proj"}).problems())
    assert any("owner/name" in p for p in Settings.from_env({**GOOD, "GITHUB_TOKEN": "t", "GITHUB_REPOS": "nope"}).problems())
    assert Settings.from_env({**GOOD, "AGENT_MAX_STEPS": "99"}).agent_max_steps == 6  # out of range -> default
    assert "ghp_SECRET" not in repr(Settings.from_env({**GOOD, "GITHUB_TOKEN": "ghp_SECRET"}))


def test_duo_settings_defaults_and_overrides():
    from config import DEFAULT_CRITIC_MODELS, DEFAULT_MODELS
    d = Settings.from_env(GOOD)
    assert d.critic_models == DEFAULT_CRITIC_MODELS and d.duo_max_rounds == 2
    assert d.critic_models[0] not in DEFAULT_MODELS  # a different model family on purpose
    o = Settings.from_env({**GOOD, "CRITIC_MODEL": "x/one, y/two", "DUO_MAX_ROUNDS": "2"})
    assert o.critic_models == ("x/one", "y/two") and o.duo_max_rounds == 2
    assert Settings.from_env({**GOOD, "DUO_MAX_ROUNDS": "99"}).duo_max_rounds == 2


def test_token_related_settings():
    d = Settings.from_env(GOOD)
    assert d.reasoning_effort == "low" and d.request_token_budget == 7000
    assert Settings.from_env({**GOOD, "REASONING_EFFORT": " HIGH "}).reasoning_effort == "high"
    assert Settings.from_env({**GOOD, "REASONING_EFFORT": "off"}).reasoning_effort == ""
    assert Settings.from_env({**GOOD, "REASONING_EFFORT": "bogus"}).reasoning_effort == "low"
    assert Settings.from_env({**GOOD, "REQUEST_TOKEN_BUDGET": "30000"}).request_token_budget == 30000
    assert Settings.from_env({**GOOD, "REQUEST_TOKEN_BUDGET": "5"}).request_token_budget == 7000
