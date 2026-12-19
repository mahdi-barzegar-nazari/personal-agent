"""Supabase (PostgREST) store used to remember which Telegram updates were already handled."""
import json
import urllib.error
import urllib.request

TABLE = "agent_processed_updates"


class StoreError(Exception):
    pass


class SupabaseStore:
    def __init__(self, url: str, key: str, timeout: float = 8):
        self.base = f"{url}/rest/v1/{TABLE}"
        self.timeout = timeout
        # Same header pattern as the existing gateway project.
        self.headers = {"apikey": key, "Authorization": f"Bearer {key}", "Content-Type": "application/json"}

    def _request(self, method: str, url: str, payload=None) -> int:
        data = json.dumps(payload).encode() if payload is not None else None
        headers = dict(self.headers, Prefer="return=minimal")
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except (urllib.error.URLError, TimeoutError) as exc:
            raise StoreError(f"request failed: {type(exc).__name__}") from None

    def claim_update(self, update_id: int) -> bool:
        """True if this is the first time we see the update; False if it was already handled."""
        status = self._request("POST", self.base, {"update_id": int(update_id)})
        if status in (200, 201, 204):
            return True
        if status == 409:  # primary key already exists
            return False
        raise StoreError(f"unexpected HTTP {status}")

    def release_update(self, update_id: int) -> None:
        status = self._request("DELETE", f"{self.base}?update_id=eq.{int(update_id)}")
        if status not in (200, 204):
            raise StoreError(f"unexpected HTTP {status}")
