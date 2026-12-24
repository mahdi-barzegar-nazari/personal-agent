"""Evidence for the critic, gathered by CODE (no model involved): the repo's file list plus the files the draft
mentions, plus a few files that usually settle questions about setup (.env.example, config.py, app.py, ...).

Why: a critic that explores the repo itself needs many model calls, and every call resends the growing context. On a
free tier (8,000 tokens per minute per model) that quickly runs out. Gathering the facts in code costs a few GitHub
calls and no tokens, and the critic then needs only one model call.
"""
import posixpath
import re
from dataclasses import dataclass, field

from services.github import ToolError, is_secret_path

PRIORITY = (".env.example", "config.py", "app.py", "pyproject.toml", "requirements.txt", "package.json", "README.md")
SKIP_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".zip", ".gz", ".lock", ".svg", ".woff", ".woff2")
_PATH = re.compile(r"\.?[A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]{1,8}")  # a leading dot is allowed: .env.example
CUT = "\n[... ادامه‌ی فایل برای کم کردن حجم نیومد ...]"


@dataclass
class Evidence:
    text: str = ""
    labels: list = field(default_factory=list)  # files whose content was included
    error: str = ""                             # why gathering failed, if it did


class EvidenceBuilder:
    def __init__(self, reader, repo=None, *, max_files=4, per_file=2000, max_chars=6500, max_paths=80, max_size=60_000):
        self.reader, self.repo = reader, repo
        self.max_files, self.per_file, self.max_chars = max_files, per_file, max_chars
        self.max_paths, self.max_size = max_paths, max_size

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

        for token in _PATH.findall(draft or ""):
            token = token[2:] if token.startswith("./") else token.lstrip("/")
            if token in sizes:
                add(token)
            elif "/" not in token and len(by_name.get(token, [])) == 1:
                add(by_name[token][0])  # the draft says "config.py" and there is exactly one such file
        for name in PRIORITY:
            add(name)

        parts, labels, used = [], [], 0
        for path in picks[: self.max_files]:
            try:
                text = self.reader.read_file(self.repo, path)
            except ToolError:
                continue
            if len(text) > self.per_file:
                text = text[: self.per_file] + CUT
            if used + len(text) > self.max_chars and parts:
                break
            parts.append(f"[file: {path}]\n{text}")
            labels.append(path)
            used += len(text)

        listing = "\n".join(paths[: self.max_paths])
        if len(paths) > self.max_paths:
            listing += f"\n(+{len(paths) - self.max_paths} more)"
        block = f"فهرست فایل‌های ریپو ({len(paths)} فایل):\n{listing}\n\nمحتوای فایل‌های مرتبط:\n" + "\n\n".join(parts)
        return Evidence(text=block, labels=labels)
