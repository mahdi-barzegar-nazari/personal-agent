"""Readable text out of an HTML page, and cutting long text into parts without losing anything."""
import re
from html.parser import HTMLParser

SKIP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "button", "iframe", "select"}
BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "tr", "br", "blockquote", "section", "article", "pre"}
MIN_ARTICLE_CHARS = 500


class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.everything, self.article, self.title = [], [], []
        self.skipping, self.in_article, self.in_title = 0, 0, False

    def _add(self, text: str) -> None:
        self.everything.append(text)
        if self.in_article:
            self.article.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in SKIP:
            self.skipping += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "article":
            self.in_article += 1
        if tag in BLOCK:
            self._add("\n")

    def handle_endtag(self, tag):
        if tag in SKIP:
            self.skipping = max(0, self.skipping - 1)
        elif tag == "title":
            self.in_title = False
        elif tag == "article":
            self.in_article = max(0, self.in_article - 1)
        if tag in BLOCK:
            self._add("\n")

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)
        elif not self.skipping:
            self._add(data)


def tidy(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line)


def read_html(data: bytes, content_type: str = ""):
    """(title, text)."""
    match = re.search(r"charset=([\w\-]+)", content_type) or re.search(rb'charset=["\']?([\w\-]+)', data[:2000])
    charset = match[1] if match else "utf-8"
    try:
        html = data.decode(charset.decode() if isinstance(charset, bytes) else charset, "replace")
    except LookupError:
        html = data.decode("utf-8", "replace")
    parser = _Text()
    parser.feed(html)
    article = tidy("".join(parser.article))
    body = article if len(article) >= MIN_ARTICLE_CHARS else tidy("".join(parser.everything))
    return " ".join("".join(parser.title).split()), body


def split_parts(text: str, size: int) -> list:
    """Parts of at most `size` characters, cut between lines when possible, else between words."""
    parts, current = [], ""
    for line in text.split("\n"):
        while len(line) > size:
            cut = line.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if current:
                parts.append(current)
                current = ""
            parts.append(line[:cut])
            line = line[cut:].lstrip()
        if current and len(current) + 1 + len(line) > size:
            parts.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    return parts + [current] if current else parts


def mostly_persian(text: str) -> bool:
    letters = [c for c in text[:3000] if c.isalpha()]
    return bool(letters) and sum("\u0600" <= c <= "\u06ff" for c in letters) > len(letters) / 2
