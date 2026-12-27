"""Supabase store and Telegram client against local stub servers (no real network)."""
import json

import pytest

from services import telegram_api
from services.store import TABLE, SupabaseStore, StoreError
from tests.fakes import StubServer


def test_store_claim_new_duplicate_and_error():
    codes = iter([201, 409, 500])
    stub = StubServer(lambda m, p, h, b: (next(codes), b""))
    try:
        store = SupabaseStore(stub.url, "sb_secret_k")
        assert store.claim_update(10) is True
        assert store.claim_update(10) is False
        with pytest.raises(StoreError):
            store.claim_update(10)
        method, path, headers, body = stub.requests[0]
        assert method == "POST" and path == f"/rest/v1/{TABLE}" and json.loads(body) == {"update_id": 10}
        lowered = {k.lower(): v for k, v in headers.items()}  # HTTP header names are case-insensitive
        assert lowered["apikey"] == "sb_secret_k" and lowered["authorization"] == "Bearer sb_secret_k"
    finally:
        stub.close()


def test_store_release_uses_integer_filter():
    stub = StubServer(lambda m, p, h, b: (204, b""))
    try:
        SupabaseStore(stub.url, "k").release_update(42)
        method, path, _, _ = stub.requests[0]
        assert method == "DELETE" and path == f"/rest/v1/{TABLE}?update_id=eq.42"
    finally:
        stub.close()


def test_store_unreachable_raises_storeerror():
    with pytest.raises(StoreError):
        SupabaseStore("http://127.0.0.1:9", "k", timeout=1).claim_update(1)


def test_telegram_send_and_errors(monkeypatch):
    stub = StubServer(lambda m, p, h, b: (200, b'{"ok":true,"result":true}') if "sendMessage" in p
                      else (401, b'{"ok":false}'))
    try:
        monkeypatch.setattr(telegram_api, "API", stub.url)
        telegram_api.send_message("123456789:TOKEN", 5, "hi")
        _, path, _, body = stub.requests[0]
        assert path == "/bot123456789:TOKEN/sendMessage" and json.loads(body) == {"chat_id": 5, "text": "hi",
                                                                              "link_preview_options": {"is_disabled": True}}
        with pytest.raises(telegram_api.TelegramError) as exc:
            telegram_api.get_webhook_info("123456789:TOKEN")
        assert "TOKEN" not in str(exc.value) and "401" in str(exc.value)
    finally:
        stub.close()


def test_telegram_set_webhook_payload(monkeypatch):
    stub = StubServer(lambda m, p, h, b: (200, b'{"ok":true,"result":true}'))
    try:
        monkeypatch.setattr(telegram_api, "API", stub.url)
        telegram_api.set_webhook("t", "https://x.vercel.app/api/webhook", "sec" * 8)
        payload = json.loads(stub.requests[0][3])
        assert payload["secret_token"] == "sec" * 8 and payload["allowed_updates"] == ["message", "callback_query"]
        assert payload["drop_pending_updates"] is True
    finally:
        stub.close()


def test_store_error_message_has_status_and_postgrest_reason_but_no_key():
    body = b'{"code":"PGRST205","message":"Could not find the table public.agent_processed_updates"}'
    stub = StubServer(lambda m, p, h, b: (404, body))
    try:
        with pytest.raises(StoreError) as exc:
            SupabaseStore(stub.url, "sb_secret_SUPERSECRETVALUE123").claim_update(1)
        text = str(exc.value)
        assert "404" in text and "PGRST205" in text and "SUPERSECRET" not in text
    finally:
        stub.close()


def test_telegram_refusal_reason_is_included_in_the_error():
    stub = StubServer(lambda m, p, h, b: (400, b'{"ok":false,"description":"Bad Request: can\'t parse entities"}'))
    original = telegram_api.API
    telegram_api.API = stub.url
    try:
        with pytest.raises(telegram_api.TelegramError) as exc:
            telegram_api.send_message("123456789:TOKEN", 5, "x", parse_mode="HTML")
        assert "HTTP 400" in str(exc.value) and "parse entities" in str(exc.value) and "TOKEN" not in str(exc.value)
        assert json.loads(stub.requests[0][3])["parse_mode"] == "HTML"
    finally:
        telegram_api.API = original
        stub.close()
