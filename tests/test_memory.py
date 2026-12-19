"""Memory and usage counter against a local stub of the Supabase REST API."""
import json

import pytest

from services.memory import MESSAGES, USAGE, Memory, Usage
from services.supabase_rest import RestClient, StoreError
from tests.fakes import StubServer


def _rest(stub):
    return RestClient(stub.url, "sb_secret_k")


def test_recent_returns_oldest_first_and_builds_the_query():
    rows = [{"role": "assistant", "content": "b"}, {"role": "user", "content": "a"}]  # newest first, as asked
    stub = StubServer(lambda m, p, h, body: (200, json.dumps(rows).encode()))
    try:
        assert Memory(_rest(stub)).recent(42, 10) == [{"role": "user", "content": "a"},
                                                      {"role": "assistant", "content": "b"}]
        method, path, _, _ = stub.requests[0]
        assert method == "GET" and path.startswith(f"/rest/v1/{MESSAGES}?select=role,content&chat_id=eq.42")
        assert "order=created_at.desc" in path and path.endswith("limit=10")
    finally:
        stub.close()


def test_recent_with_zero_limit_makes_no_request():
    stub = StubServer(lambda m, p, h, b: (500, b""))
    try:
        assert Memory(_rest(stub)).recent(1, 0) == []
        assert stub.requests == []
    finally:
        stub.close()


def test_recent_ignores_malformed_rows_and_raises_on_errors():
    rows = [{"role": "system", "content": "x"}, {"role": "user"}, {"role": "user", "content": "ok"}]
    stub = StubServer(lambda m, p, h, b: (200, json.dumps(rows).encode()))
    try:
        assert Memory(_rest(stub)).recent(1, 5) == [{"role": "user", "content": "ok"}]
    finally:
        stub.close()
    bad = StubServer(lambda m, p, h, b: (401, b'{"message":"nope"}'))
    try:
        with pytest.raises(StoreError) as exc:
            Memory(_rest(bad)).recent(1, 5)
        assert "401" in str(exc.value)
    finally:
        bad.close()


def test_append_pair_sends_two_rows_with_increasing_timestamps():
    stub = StubServer(lambda m, p, h, b: (201, b""))
    try:
        Memory(_rest(stub)).append_pair(7, "سلام", "علیک")
        method, path, _, body = stub.requests[0]
        rows = json.loads(body)
        assert method == "POST" and path == f"/rest/v1/{MESSAGES}"
        assert [r["role"] for r in rows] == ["user", "assistant"] and {r["chat_id"] for r in rows} == {7}
        assert rows[0]["created_at"] < rows[1]["created_at"]
    finally:
        stub.close()


def test_clear_deletes_only_that_chat():
    stub = StubServer(lambda m, p, h, b: (204, b""))
    try:
        Memory(_rest(stub)).clear(9)
        assert stub.requests[0][0] == "DELETE" and stub.requests[0][1] == f"/rest/v1/{MESSAGES}?chat_id=eq.9"
    finally:
        stub.close()


def test_usage_bump_calls_the_rpc_and_parses_the_number():
    stub = StubServer(lambda m, p, h, b: (200, b"3"))
    try:
        assert Usage(_rest(stub)).bump(5) == 3
        method, path, _, body = stub.requests[0]
        sent = json.loads(body)
        assert method == "POST" and path == "/rest/v1/rpc/agent_bump_usage" and sent["p_chat"] == 5
        assert len(sent["p_day"]) == 10  # YYYY-MM-DD
    finally:
        stub.close()


def test_usage_errors_and_today():
    bad = StubServer(lambda m, p, h, b: (404, b'{"message":"function not found"}'))
    try:
        with pytest.raises(StoreError):
            Usage(_rest(bad)).bump(1)
    finally:
        bad.close()
    ok = StubServer(lambda m, p, h, b: (200, b'[{"count": 4}]'))
    try:
        assert Usage(_rest(ok)).today(1) == 4
        assert ok.requests[0][1].startswith(f"/rest/v1/{USAGE}?select=count&day=eq.")
    finally:
        ok.close()
    empty = StubServer(lambda m, p, h, b: (200, b"[]"))
    try:
        assert Usage(_rest(empty)).today(1) == 0
    finally:
        empty.close()
