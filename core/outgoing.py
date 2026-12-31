"""A reply that carries buttons. Plain replies stay plain strings."""
from dataclasses import dataclass, field


@dataclass
class Outgoing:
    text: str
    buttons: list = field(default_factory=list)  # one row: [(label, callback data), ...]
    copies: list = field(default_factory=list)   # copy-to-clipboard buttons: [(label, text), ...], two per row
    rows: list = field(default_factory=list)     # more rows of callback buttons, under the first one


@dataclass
class Send:
    """Returned by a button: send these as new messages and leave the message with the button as it is."""
    reply: object
