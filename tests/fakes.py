"""Small test doubles shared by several test files."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core.webhook import Deps

SECRET = "s" * 32
OWNER = 111


class FakeStore:
    def __init__(self, seen=None, fail_claim=False):
        self.seen = set(seen or [])
        self.fail_claim = fail_claim
        self.claimed, self.released = [], []

    def claim_update(self, update_id):
        if self.fail_claim:
            raise RuntimeError("db down")
        if update_id in self.seen:
            return False
        self.seen.add(update_id)
        self.claimed.append(update_id)
        return True

    def release_update(self, update_id):
        self.seen.discard(update_id)
        self.released.append(update_id)


class Sender:
    def __init__(self, fail=False):
        self.fail = fail
        self.sent = []

    def __call__(self, chat_id, text):
        if self.fail:
            raise RuntimeError("telegram down")
        self.sent.append((chat_id, text))


def make_deps(store=None, sender=None):
    return Deps(owner_id=OWNER, webhook_secret=SECRET, store=store or FakeStore(), send=sender or Sender())


def update(text="/ping", update_id=1, user=OWNER, chat_type="private", chat_id=999):
    import json
    return json.dumps({
        "update_id": update_id,
        "message": {"from": {"id": user}, "chat": {"id": chat_id, "type": chat_type}, "text": text},
    }).encode()


class StubServer:
    """Runs a tiny local HTTP server; `responder(method, path, headers, body) -> (status, json_bytes)`."""

    def __init__(self, responder):
        self.requests = []
        outer = self

        class H(BaseHTTPRequestHandler):
            def _do(self):
                n = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(n)
                outer.requests.append((self.command, self.path, dict(self.headers), body))
                status, payload = responder(self.command, self.path, dict(self.headers), body)
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_POST = do_DELETE = do_GET = _do

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
