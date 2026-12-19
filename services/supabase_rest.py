"""Tiny PostgREST client (stdlib only) shared by the update store, memory and usage counter."""
import json
import urllib.error
import urllib.request

from utils.log import redact


class StoreError(Exception):
    pass


class RestClient:
    def __init__(self, url: str, key: str, timeout: float = 8):
        self.base = f"{url}/rest/v1"
        self.timeout = timeout
        # Same header pattern as the existing gateway project.
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def request(self, method: str, path: str, payload=None, prefer="return=minimal"):
        """Returns (status, text). For error statuses, text is a short redacted explanation from PostgREST."""
        data = json.dumps(payload).encode() if payload is not None else None
        headers = dict(self.headers)
        if prefer:
            headers["Prefer"] = prefer
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.read(262144).decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            try:
                text = redact(exc.read(300).decode("utf-8", errors="replace").strip())
            except Exception:
                text = ""
            return exc.code, text
        except (urllib.error.URLError, TimeoutError) as exc:
            raise StoreError(f"request failed: {type(exc).__name__}") from None
