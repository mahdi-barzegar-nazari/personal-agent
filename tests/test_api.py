"""Real HTTP against the WSGI app (served with the stdlib wsgiref server), with fake dependencies injected."""
import json
import threading
import urllib.error
import urllib.request
from wsgiref.simple_server import WSGIRequestHandler, make_server

import app as vercel_app
from tests.fakes import SECRET, FakeStore, Sender, make_deps, update


class _Quiet(WSGIRequestHandler):
    def log_message(self, *args):
        pass


def _serve():
    server = make_server("127.0.0.1", 0, vercel_app.app, handler_class=_Quiet)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}"


def _send(url, body, secret=SECRET, method="POST"):
    headers = {"Content-Type": "application/json"}
    if secret is not None:
        headers["X-Telegram-Bot-Api-Secret-Token"] = secret
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def test_post_flow_over_real_http(monkeypatch):
    sender = Sender()
    monkeypatch.setattr(vercel_app, "_deps_factory", lambda: (make_deps(FakeStore(), sender), []))
    server, url = _serve()
    try:
        assert _send(url + "/api/webhook", update("/ping", 1)) == 200
        assert sender.sent == [(999, "pong")]
        assert _send(url + "/api/webhook", update("/ping", 2), secret="nope") == 403
        assert _send(url + "/api/webhook", update("/ping", 3), secret=None) == 403
        assert len(sender.sent) == 1
    finally:
        server.shutdown()


def test_works_on_any_path_and_rejects_other_methods(monkeypatch):
    sender = Sender()
    monkeypatch.setattr(vercel_app, "_deps_factory", lambda: (make_deps(FakeStore(), sender), []))
    server, url = _serve()
    try:
        assert _send(url + "/", update("/ping", 1)) == 200
        assert _send(url + "/x", b"", method="DELETE") == 405
    finally:
        server.shutdown()


def test_incomplete_config_is_500_and_health_lists_names_only(monkeypatch):
    monkeypatch.setattr(vercel_app, "_deps_factory", lambda: (None, ["SUPABASE_URL must start with https://."]))
    server, url = _serve()
    try:
        assert _send(url + "/api/webhook", update()) == 500
        with urllib.request.urlopen(url + "/api/webhook", timeout=5) as r:
            report = json.loads(r.read())
        assert report == {"ok": False, "problems": ["SUPABASE_URL must start with https://."]}
    finally:
        server.shutdown()


def test_health_ok_when_configured(monkeypatch):
    monkeypatch.setattr(vercel_app, "_deps_factory", lambda: (make_deps(), []))
    server, url = _serve()
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            assert json.loads(r.read()) == {"ok": True, "problems": []}
    finally:
        server.shutdown()


def test_oversized_body_is_refused_without_reading_or_processing_it(monkeypatch):
    built = []
    monkeypatch.setattr(vercel_app, "_deps_factory", lambda: built.append(1) or (make_deps(), []))
    server, url = _serve()
    try:
        # The server answers 413 and closes without reading the body, so a client that is still sending may see
        # either the 413 or a connection reset; both mean "refused". What must hold: nothing was processed.
        try:
            outcome = _send(url, b"x" * 1_000_001)
        except (ConnectionError, urllib.error.URLError):
            outcome = "reset"
        assert outcome in (413, "reset")
        assert built == []
    finally:
        server.shutdown()


def test_real_env_wiring_builds_deps(monkeypatch):
    for k, v in {"TELEGRAM_BOT_TOKEN": "t", "OWNER_TELEGRAM_ID": "5", "WEBHOOK_SECRET": "w" * 20,
                 "SUPABASE_URL": "https://x.supabase.co", "SUPABASE_SECRET_KEY": "k", "GROQ_API_KEYS": "gsk_x"}.items():
        monkeypatch.setenv(k, v)
    deps, problems = vercel_app._build_deps()
    assert problems == [] and deps.owner_id == (5,)
    assert callable(deps.respond) and deps.respond.__self__.selftest is not None and deps.respond.__self__.duo is not None
    for k in ("TELEGRAM_BOT_TOKEN", "WEBHOOK_SECRET"):
        monkeypatch.delenv(k)
    deps, problems = vercel_app._build_deps()
    assert deps is None and len(problems) == 2
