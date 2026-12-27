"""Evidence for the critic, gathered by CODE (no model involved): the repo's file list plus the files the draft
mentions. The files that usually settle questions about setup (.env.example, config.py, app.py) are always included,
so a draft that mentions many other files cannot push them out.

Why: a critic that explores the repo itself needs many model calls, and every call resends the growing context. On a
free tier (8,000 tokens per minute per model) that quickly runs out. Gathering the facts in code costs a few GitHub
calls and no tokens, and the critic then needs only one model call.
"""
import posixpath
import re
from dataclasses import dataclass, field

from services.github import ToolError, is_secret_path

CORE = (".env.example", "config.py", "app.py")  # always included, before anything the draft mentions
PRIORITY = ("pyproject.toml", "requirements.txt", "package.json", "README.md")
SKIP_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".lock", ".svg", ".woff", ".woff2")
_PATH = re.compile(r"\.?[A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]{1,8}")  # a leading dot is allowed: .env.example
CUT = "\n[... ادامه‌ی فایل برای کم کردن حجم نیومد ...]"
MIDDLE_CUT = "\n[... وسط فایل برای کم کردن حجم نیومد ...]\n"
MIN_PART = 200  # less room than this is not worth a file
# Only tokens with these extensions are treated as file names (so "vercel.app" or "e.g" are not).
FILE_EXTENSIONS = ("py", "txt", "toml", "json", "yaml", "yml", "md", "sql", "sh", "js", "ts", "cfg", "ini", "example", "lock")
NAME_SOURCES = (".env.example", "config.py")  # where setting names are defined
_ENV_NAME = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_MORE = re.compile(r"call again with offset=(\d+)")
_EXAMPLE_SETTING = re.compile(r"(?m)^[ \t]*#?[ \t]*([A-Z][A-Z0-9_]+)=")    # NAME= or # NAME= in .env.example
_CODE_SETTING = re.compile(r"""["']([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)["']""")  # env.get("NAME") in config.py


def shorten(text: str, limit: int, keep_end: bool) -> str:
    """Cut to about `limit` characters and say so. keep_end keeps the end too: in config.py and app.py the checks and
    the request handling are at the bottom."""
    if len(text) <= limit:
        return text
    if not keep_end:
        return text[:limit] + CUT
    head = limit // 3
    return text[:head] + MIDDLE_CUT + text[-(limit - head):]


def setting_names(example: str, code: str) -> list:
    return sorted(set(_EXAMPLE_SETTING.findall(example)) | set(_CODE_SETTING.findall(code)))


def _clean_token(token: str) -> str:
    return token[2:] if token.startswith("./") else token.lstrip("/")


def missing_files(draft: str, paths) -> list:
    """File names the draft mentions that exist nowhere in the repo (a .env the user creates is fine)."""
    names = {posixpath.basename(p) for p in paths}
    found = []
    for token in _PATH.findall(draft or ""):
        token = _clean_token(token)
        base = posixpath.basename(token)
        if "." not in base or base.rsplit(".", 1)[1].lower() not in FILE_EXTENSIONS or base == ".env":
            continue
        if token not in paths and base not in names and token not in found:
            found.append(token)
    return found


def unknown_names(draft: str, sources: str) -> list:
    """SETTING_LIKE names in the draft that the repo's own config files never mention."""
    known = set(_ENV_NAME.findall(sources))
    if not known:
        return []  # no config files to compare with: better to say nothing than to guess
    return list(dict.fromkeys(n for n in _ENV_NAME.findall(draft or "") if n not in known))


@dataclass
class Evidence:
    text: str = ""
    labels: list = field(default_factory=list)  # files whose content was included
    error: str = ""                             # why gathering failed, if it did
    missing_files: list = field(default_factory=list)
    unknown_names: list = field(default_factory=list)


class EvidenceBuilder:
    def __init__(self, reader, repo=None, *, max_files=6, per_file=1500, max_chars=5500, max_paths=80, max_size=60_000):
        self.reader, self.repo = reader, repo
        self.max_files, self.per_file, self.max_chars = max_files, per_file, max_chars
        self.max_paths, self.max_size = max_paths, max_size

    def _read_all(self, path: str) -> str:
        """The whole file (a few chunks at most), for the name check; the prompt only gets a shortened part."""
        text, offset = "", 0
        for _ in range(8):
            try:
                body, _, footer = self.reader.read_file(self.repo, path, offset).rpartition("\n")
            except ToolError:
                break
            text += body
            more = _MORE.search(footer)
            if not more:
                break
            offset = int(more.group(1))
        return text

    def build(self, draft: str) -> Evidence:
        try:
            files = self.reader.file_paths(self.repo)
        except Exception as exc:  # evidence is a bonus: failing to gather it must never stop the duo
            return Evidence(error=f"{type(exc).__name__}: {str(exc)[:120]}")
        sizes = dict(files)
        paths = [path for path, _ in files]
        by_name = {}
        for path in paths:
            by_name.setdefault(posixpath.basename(path), []).append(path)

        picks = []

        def add(path):
            if (path in sizes and path not in picks and not is_secret_path(path)
                    and not path.lower().endswith(SKIP_SUFFIX) and sizes[path] <= self.max_size):
                picks.append(path)

        for name in CORE:
            add(name)
        for token in _PATH.findall(draft or ""):
            token = _clean_token(token)
            if token in sizes:
                add(token)
            elif "/" not in token and len(by_name.get(token, [])) == 1:
                add(by_name[token][0])  # the draft says "config.py" and there is exactly one such file
        for name in PRIORITY:
            add(name)

        parts, labels, used = [], [], 0
        for path in picks[: self.max_files]:
            cap = self.per_file + 500 if path == ".env.example" else self.per_file  # its comments matter: keep it whole
            limit = min(cap, self.max_chars - used)
            if limit < MIN_PART:
                break
            core = path in CORE
            try:
                text = self._read_all(path) if core else self.reader.read_file(self.repo, path)
            except ToolError:
                continue
            if not text:
                continue
            text = shorten(text, limit, keep_end=core)
            parts.append(f"[file: {path}]\n{text}")
            labels.append(path)
            used += len(text)

        listing = "\n".join(paths[: self.max_paths])
        if len(paths) > self.max_paths:
            listing += f"\n(+{len(paths) - self.max_paths} more)"
        block = f"فهرست فایل‌های ریپو ({len(paths)} فایل):\n{listing}\n\nمحتوای فایل‌های مرتبط:\n" + "\n\n".join(parts)
        contents = {name: self._read_all(name) for name in NAME_SOURCES if name in sizes}
        sources = "\n".join(contents.values())
        settings = setting_names(contents.get(".env.example", ""), contents.get("config.py", ""))
        if settings:  # models misread commented-out or truncated lines; this list is complete
            block += ("\n\nهمه‌ی متغیرهای تنظیمی پروژه (استخراج‌شده توسط کد از .env.example و config.py؛ کامل و قطعی، "
                      "حتی اون‌هایی که توی فایل با # کامنت شدن):\n" + "، ".join(settings))
        return Evidence(text=block, labels=labels, missing_files=missing_files(draft, set(paths)),
                        unknown_names=unknown_names(draft, sources))
