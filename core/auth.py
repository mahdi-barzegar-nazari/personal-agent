"""Who may talk to the bot. Fails closed: no valid owner id means nobody is allowed."""
from typing import Optional


def should_handle(user_id: Optional[int], chat_type: str, owner_id: Optional[int]) -> bool:
    """True only for the owner, in a private chat."""
    if owner_id is None or user_id is None:
        return False
    if chat_type != "private":
        return False
    return user_id in owner_id if isinstance(owner_id, tuple) else user_id == owner_id
