"""Makes model text readable in Telegram, in an RTL (Persian) chat.

What it fixes:
- Markdown tables are not rendered by Telegram, so they become simple bullet lines.
- **bold**, `code` and code fences become Telegram HTML (with a plain-text fallback if Telegram rejects the HTML).
- A line that starts with an English word is laid out left-to-right by Telegram and looks scrambled next to Persian
  lines. Every line gets an invisible RIGHT-TO-LEFT MARK in front, so it is always laid out right-to-left.
- Long replies are split into several messages at line boundaries.
"""
import logging
import re

from services import telegram_api

log = logging.getLogger("agent.format")

RLM = "\u200f"  # invisible right-to-left mark: a strong RTL character that sets the line direction
# A link written by CODE (never by a model: web.py strips these control characters from anything it did not build).
LINK = "\x01{label}\x02{url}\x01"
_LINK = re.compile(r"\x01([^\x01\x02]+)\x02(https?://[^\x01\x02\s]+)\x01")
LINK_PATTERN = _LINK
_TABLE_ROW = re.compile(r"^\s*\|.*\|\s*$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _cells(line: str) -> list:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def normalize(text: str) -> str:
    """Tables -> bullet lines, headings -> bold, "- " -> bullets, [x](url) -> x (url). Code fences are left alone."""
    lines = text.replace("\r\n", "\n").split("\n")
    out, i, in_fence = [], 0, False
    while i < len(lines):
        line = lines[i]
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            i += 1
            continue
        if in_fence:
            out.append(line)
            i += 1
            continue
        if _TABLE_ROW.match(line) and i + 1 < len(lines) and _TABLE_SEP.match(lines[i + 1]):
            i += 2  # drop the header row and the |---| row; keep the data rows as bullets
            while i < len(lines) and _TABLE_ROW.match(lines[i]):
                cells = [c for c in _cells(lines[i]) if c]
                if cells:
                    out.append("• " + " — ".join(cells))
                i += 1
            continue
        heading = re.match(r"^\s{0,3}#{1,6}\s+(.*\S)\s*$", line)
        if heading:
            line = "**" + heading.group(1).replace("**", "") + "**"
        else:
            line = re.sub(r"^(\s*)[-*]\s+", r"\1• ", line)
        line = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)", r"\1 (\2)", line)
        out.append(line)
        i += 1
    return "\n".join(out)


def split_message(text: str, limit: int = 3500) -> list:
    """Split at line boundaries; a code fence that is open at a cut is closed and reopened."""
    if len(text) <= limit:
        return [text]
    parts, current, size, fence_open = [], [], 0, False
    for line in text.split("\n"):
        pieces = [line[k:k + limit] for k in range(0, len(line), limit)] or [""]
        for piece in pieces:
            if size + len(piece) + 1 > limit and current:
                parts.append("\n".join(current) + ("\n```" if fence_open else ""))
                current = ["```"] if fence_open else []
                size = sum(len(x) + 1 for x in current)
            current.append(piece)
            size += len(piece) + 1
        if line.strip().startswith("```"):
            fence_open = not fence_open
    if current:
        parts.append("\n".join(current))
    return parts


def _inline(line: str, html: bool) -> str:
    if not line.strip():
        return line
    spans = []

    def stash(match):
        spans.append(match.group(1))
        return f"\x00{len(spans) - 1}\x00"

    tmp = re.sub(r"`([^`\n]+)`", stash, line)
    if html:
        tmp = _esc(tmp)
        tmp = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", tmp)
        tmp = re.sub(r"\x00(\d+)\x00", lambda m: "<code>" + _esc(spans[int(m.group(1))]) + "</code>", tmp)
        tmp = _LINK.sub(lambda m: f'<a href="{m[2].replace(chr(34), "%22")}">{m[1]}</a>', tmp)
    else:
        tmp = tmp.replace("**", "")
        tmp = _LINK.sub(r"\1: \2", tmp)
        tmp = re.sub(r"\x00(\d+)\x00", lambda m: spans[int(m.group(1))], tmp)
    return RLM + tmp


def render(part: str, html: bool) -> str:
    out, code, in_fence = [], [], False

    def flush():
        body = "\n".join(code)
        out.append(f"<pre>{_esc(body)}</pre>" if html else body)
        code.clear()

    for line in part.split("\n"):
        if line.strip().startswith("```"):
            if in_fence:
                flush()
            in_fence = not in_fence
            continue
        if in_fence:
            code.append(line)
        else:
            out.append(_inline(line, html))
    if in_fence and code:
        flush()
    return "\n".join(out)


def _send_part(token: str, chat_id: int, part: str) -> None:
    try:
        telegram_api.send_message(token, chat_id, render(part, True), parse_mode="HTML")
    except telegram_api.TelegramError as exc:
        if "parse" not in str(exc).lower():  # only an HTML problem justifies the plain-text retry
            raise
        log.error("Telegram rejected the HTML; resending as plain text (%s)", exc)
        telegram_api.send_message(token, chat_id, render(part, False))


def send_formatted(token: str, chat_id: int, text: str) -> None:
    parts = split_message(normalize(text or "…"))
    for index, part in enumerate(parts):
        try:
            _send_part(token, chat_id, part)
        except telegram_api.TelegramError as exc:
            if index == 0:
                raise  # nothing was delivered: let the caller retry
            log.error("Part %d of %d could not be sent (%s)", index + 1, len(parts), exc)
            break


def _html_or_plain(text: str, deliver) -> None:
    """deliver(rendered_text, parse_mode). For short messages that must stay one message (buttons, edits)."""
    normal = normalize(text)
    try:
        deliver(render(normal, True), "HTML")
    except telegram_api.TelegramError as exc:
        if "parse" not in str(exc).lower():
            raise
        deliver(render(normal, False), None)


def send_reply(token: str, chat_id: int, reply) -> None:
    """A string, or a list of strings and Outgoing (text with buttons). Raises only if nothing was delivered, so a
    retry by Telegram cannot send the first messages twice."""
    for index, item in enumerate(reply if isinstance(reply, list) else [reply]):
        try:
            if isinstance(item, str):
                send_formatted(token, chat_id, item)
            else:
                def deliver(body, mode, copies, item=item):
                    telegram_api.send_message(token, chat_id, body, parse_mode=mode, buttons=item.buttons,
                                              copies=copies, rows=item.rows)

                try:
                    _html_or_plain(item.text, lambda body, mode: deliver(body, mode, item.copies))
                except telegram_api.TelegramError:
                    if not item.copies:
                        raise
                    _html_or_plain(item.text, lambda body, mode: deliver(body, mode, None))  # text matters more
        except telegram_api.TelegramError as exc:
            if index == 0:
                raise
            log.error("Message %d of the reply could not be sent (%s)", index + 1, exc)
            break


def edit_formatted(token: str, chat_id: int, message_id: int, reply) -> None:
    """reply: a string (the buttons disappear) or an Outgoing (its buttons stay)."""
    text, markup = reply, None
    if not isinstance(reply, str):
        text, markup = reply.text, telegram_api.keyboard(reply.buttons, reply.copies, reply.rows)
    _html_or_plain(text, lambda body, mode: telegram_api.edit_message(
        token, chat_id, message_id, body, parse_mode=mode, markup=markup))
