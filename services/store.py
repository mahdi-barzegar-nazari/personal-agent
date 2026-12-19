"""Supabase store used to remember which Telegram updates were already handled."""
from services.supabase_rest import RestClient, StoreError  # noqa: F401  (StoreError re-exported)

TABLE = "agent_processed_updates"


class SupabaseStore:
    def __init__(self, url: str, key: str, timeout: float = 8):
        self.rest = RestClient(url, key, timeout)

    def claim_update(self, update_id: int) -> bool:
        """True if this is the first time we see the update; False if it was already handled."""
        status, detail = self.rest.request("POST", f"/{TABLE}", {"update_id": int(update_id)})
        if status in (200, 201, 204):
            return True
        if status == 409:  # primary key already exists
            return False
        raise StoreError(f"HTTP {status}: {detail}")

    def release_update(self, update_id: int) -> None:
        status, detail = self.rest.request("DELETE", f"/{TABLE}?update_id=eq.{int(update_id)}")
        if status not in (200, 204):
            raise StoreError(f"HTTP {status}: {detail}")
