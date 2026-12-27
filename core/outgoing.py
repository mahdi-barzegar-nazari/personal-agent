"""A reply that carries buttons. Plain replies stay plain strings."""
from dataclasses import dataclass, field


@dataclass
class Outgoing:
    text: str
    buttons: list = field(default_factory=list)  # one row: [(label, callback data), ...]
