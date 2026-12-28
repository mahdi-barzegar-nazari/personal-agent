"""Where the things the bot sends on its own go: Telegram, Bale or both. Defaults per kind, one-item override."""
import logging

log = logging.getLogger("agent.delivery")

DOORS = ("telegram", "bale")
LABELS = {"both": "هر دو", "last": "آخرین جایی که بودم", "origin": "همون‌جا که ثبت کردم",
          "telegram": "فقط تلگرام", "bale": "فقط بله"}
KINDS = {  # name, choices in the order the button cycles through them (the first is the default)
    "once": ("یادآور یک‌باره", ("both", "last", "origin", "telegram", "bale")),
    "repeat": ("یادآور تکراری", ("last", "origin", "telegram", "bale", "both")),
    "brief": ("مرور صبح و خبرها", ("both", "last", "telegram", "bale")),
}


def chosen(kind: str, settings: dict) -> str:
    """The default the owner has for this kind."""
    value = settings.get(f"send_{kind}")
    return value if value in KINDS[kind][1] else KINDS[kind][1][0]


def following(kind: str, settings: dict) -> str:
    choices = KINDS[kind][1]
    return choices[(choices.index(chosen(kind, settings)) + 1) % len(choices)]


def resolve(kind: str, own, settings: dict) -> str:
    """'both', 'telegram' or 'bale' for one message. `own` is the choice saved on the item itself."""
    value = own if own in ("both", *DOORS) else chosen(kind, settings)
    if value == "last":
        value = settings.get("last_door")
    return value if value in DOORS else "both"  # unknown: better twice than lost


def deliver(target: str, senders: dict) -> None:
    """senders: {door: send()} for the doors that are set up. 'both' tries all of them. One door falls back to the
    other when sending fails. Raises only when nothing was delivered."""
    if target in senders and target != "both":
        order, stop_at_first = [target, *[d for d in senders if d != target]], True
    else:
        order, stop_at_first = list(senders), False
    errors = []
    for door in order:
        try:
            senders[door]()
        except Exception as exc:
            log.error("Could not deliver on %s (%s: %s)", door, type(exc).__name__, exc)
            errors.append(exc)
            continue
        if stop_at_first:
            return
    if len(errors) == len(order):
        raise errors[0]
