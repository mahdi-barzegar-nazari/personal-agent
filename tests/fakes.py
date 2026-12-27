"""Small test doubles shared by several test files."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from core import commands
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


def simple_respond(chat_id, text):
    return commands.reply_for(text) or "model-answer"


def make_deps(store=None, sender=None, respond=simple_respond):
    return Deps(owner_id=OWNER, webhook_secret=SECRET, store=store or FakeStore(),
                send=sender or Sender(), respond=respond)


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
                result = responder(self.command, self.path, dict(self.headers), body)
                status, payload = result[0], result[1]
                self.send_response(status)
                if len(result) > 2 and result[2]:
                    self.send_header("Content-Type", result[2])
                for name, value in (result[3].items() if len(result) > 3 else ()):
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_POST = do_DELETE = do_GET = do_PATCH = _do

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


class FakeLLM:
    def __init__(self, reply="جواب مدل", fail=False, models=None, fail_models=False):
        self.reply, self.fail, self.calls = reply, fail, []
        self.models, self.fail_models = (["m-one", "m-two"] if models is None else models), fail_models

    def list_models(self):
        if self.fail_models:
            raise RuntimeError("could not list models (HTTP 401)")
        return self.models

    def chat(self, messages, max_tokens, start=None):
        self.calls.append((messages, max_tokens))
        if self.fail:
            raise RuntimeError("openai/gpt-oss-120b: all 2 key(s) failed: HTTP 429")
        return self.reply


class FakeMemory:
    def __init__(self, history=None, fail_read=False, fail_write=False, fail_clear=False):
        self.history, self.fail_read, self.fail_write, self.fail_clear = history or [], fail_read, fail_write, fail_clear
        self.saved, self.cleared = [], []

    def recent(self, chat_id, limit):
        if self.fail_read:
            raise RuntimeError("db down")
        return self.history[-limit:] if limit else []

    def append_pair(self, chat_id, user_text, assistant_text):
        if self.fail_write:
            raise RuntimeError("db down")
        self.saved.append((chat_id, user_text, assistant_text))

    def clear(self, chat_id):
        if self.fail_clear:
            raise RuntimeError("db down")
        self.cleared.append(chat_id)


class FakeUsage:
    def __init__(self, start=0, fail=False):
        self.n, self.fail = start, fail

    def bump(self, chat_id):
        if self.fail:
            raise RuntimeError("db down")
        self.n += 1
        return self.n

    def today(self, chat_id):
        if self.fail:
            raise RuntimeError("db down")
        return self.n


class ScriptedLLM:
    """Plays back prepared model messages; records what the agent sent each time."""

    def __init__(self, script):
        self.script, self.calls = list(script), []

    def chat_message(self, messages, max_tokens, tools=None, start=None):
        self.calls.append({"messages": [dict(m) for m in messages], "tools": tools})
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def tool_call(name, arguments, call_id="c1"):
    import json
    args = arguments if isinstance(arguments, str) else json.dumps(arguments)
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}


def say(text):
    return {"content": text, "tool_calls": []}


def ask(*calls):
    return {"content": "", "tool_calls": list(calls)}


class FakeTools:
    specs = [{"type": "function", "function": {"name": "list_files"}}]

    def __init__(self, results=None):
        self.results, self.calls = results or {}, []

    def describe(self):
        return "owner/repo"

    def call(self, name, arguments):
        self.calls.append((name, arguments))
        outcome = self.results.get(name)
        if callable(outcome):
            outcome = outcome(arguments)
        ok, text = outcome if outcome else (True, f"result of {name}")
        label = name + (f" {arguments.get('path')}" if "path" in arguments else "")
        return ok, text, label
