"""Read-only GitHub access (stdlib only), limited to an allow-list of repositories.

Uses a fine-grained token with read-only "Contents" permission. Everything it returns is DATA for the model, never
instructions; secrets-looking files are never read and key patterns are redacted from what is returned.
"""
import json
import posixpath
import urllib.error
import urllib.parse
import urllib.request

from utils.log import redact

API = "https://api.github.com"
USER_AGENT = "personal-agent/0.4"
MAX_DOWNLOAD_BYTES = 400_000   # we never download more than this from one file
READ_CHUNK_CHARS = 12_000      # what one read_file call returns; use offset to continue
MAX_LISTED = 300


class ToolError(Exception):
    """A failure the model should be told about in plain words."""


def is_secret_path(path: str) -> bool:
    name = posixpath.basename(path).lower()
    if name == ".env" or (name.startswith(".env.") and not name.endswith((".example", ".sample", ".template"))):
        return True
    if name.endswith((".pem", ".key", ".p12", ".pfx", ".keystore", ".jks")):
        return True
    if name.startswith(("id_rsa", "id_ed25519", "id_ecdsa")):
        return True
    return name in (".npmrc", ".pypirc", ".netrc", "credentials", "secrets.json", "service-account.json")


def clean_path(path) -> str:
    if not isinstance(path, str) or not path.strip():
        raise ToolError("path must be a non-empty string")
    path = path.strip().lstrip("/")
    parts = path.split("/")
    if len(path) > 300 or "\\" in path or "\x00" in path or any(p in ("..", ".") or p.startswith("~") for p in parts):
        raise ToolError("invalid path")
    return path


class GitHubReader:
    def __init__(self, token: str, repos, timeout: float = 15, base: str = API, chunk_chars: int = READ_CHUNK_CHARS):
        self.chunk_chars = chunk_chars
        self.token = token
        self.repos = list(repos)
        self.timeout = timeout
        self.base = base

    def describe(self) -> str:
        return ", ".join(self.repos)

    def check(self) -> list:
        """[(repo, ok, detail)] - can the token see each allowed repo?"""
        results = []
        for repo in self.repos:
            try:
                _, _, raw = self._get(f"/repos/{repo}", "application/vnd.github+json", 200_000)
                branch = json.loads(raw).get("default_branch", "?")
                results.append((repo, True, f"قابل خوندن (شاخه‌ی اصلی: {branch})"))
            except ToolError as exc:
                results.append((repo, False, str(exc)))
            except (ValueError, AttributeError):
                results.append((repo, False, "unreadable answer from GitHub"))
        return results

    def resolve_repo(self, repo) -> str:
        if repo in (None, ""):
            if len(self.repos) == 1:
                return self.repos[0]
            raise ToolError(f"repo is required; allowed: {self.describe()}")
        if not isinstance(repo, str):
            raise ToolError("repo must be a string like owner/name")
        for allowed in self.repos:
            if allowed.lower() == repo.strip().lower():
                return allowed
        raise ToolError(f"repo not allowed; allowed: {self.describe()}")

    def _get(self, path: str, accept: str, limit: int):
        request = urllib.request.Request(self.base + path, headers={
            "Authorization": f"Bearer {self.token}", "Accept": accept,
            "X-GitHub-Api-Version": "2022-11-28", "User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, response.headers.get("Content-Type", ""), response.read(limit + 1)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise ToolError("not found (wrong path, or the token cannot see this repo)") from None
            if exc.code in (401, 403, 429):
                raise ToolError(f"GitHub refused the request (HTTP {exc.code}): bad token, missing permission "
                                "or rate limit") from None
            raise ToolError(f"GitHub error HTTP {exc.code}") from None
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ToolError(f"could not reach GitHub ({type(exc).__name__})") from None

    def _tree(self, repo: str):
        """(default branch, [(path, size)], truncated?) for one allowed repo."""
        _, _, raw = self._get(f"/repos/{repo}", "application/vnd.github+json", 200_000)
        try:
            branch = json.loads(raw)["default_branch"]
        except (ValueError, KeyError, TypeError):
            raise ToolError("unreadable answer from GitHub") from None
        tree_path = f"/repos/{repo}/git/trees/{urllib.parse.quote(branch, safe='')}?recursive=1"
        _, _, raw = self._get(tree_path, "application/vnd.github+json", 8_000_000)
        try:
            data = json.loads(raw)
            files = sorted((item["path"], item.get("size", 0)) for item in data["tree"] if item.get("type") == "blob")
        except (ValueError, KeyError, TypeError):
            raise ToolError("unreadable answer from GitHub") from None
        return branch, files, bool(data.get("truncated"))

    def file_paths(self, repo=None) -> list:
        """[(path, size)] of every file in an allowed repo."""
        return self._tree(self.resolve_repo(repo))[1]

    def list_files(self, repo, prefix="") -> str:
        repo = self.resolve_repo(repo)
        if prefix not in (None, "") and not isinstance(prefix, str):
            raise ToolError("prefix must be a string")
        prefix = (prefix or "").strip().lstrip("/")
        branch, everything, truncated = self._tree(repo)
        files = [(p, size) for p, size in everything if p.startswith(prefix)]
        lines = [f"{p}  ({size} bytes)" for p, size in files[:MAX_LISTED]]
        header = f"{repo} @ {branch}: {len(files)} file(s)" + (f" under '{prefix}'" if prefix else "")
        if not prefix:  # one-line map of the top level, so structure questions need no extra reads
            folders = {}
            for path, _ in everything:
                if "/" in path:
                    top = path.split("/", 1)[0]
                    folders[top] = folders.get(top, 0) + 1
            header += "\ntop-level folders: " + (
                ", ".join(f"{name}/ ({count} files)" for name, count in sorted(folders.items())) or "none")
        notes = []
        if len(files) > MAX_LISTED:
            notes.append(f"[only the first {MAX_LISTED} shown; use a prefix to narrow down]")
        if truncated:
            notes.append("[GitHub truncated the tree; the repo is very large]")
        return "\n".join([header, *lines, *notes])

    def read_file(self, repo, path, offset=0) -> str:
        repo = self.resolve_repo(repo)
        path = clean_path(path)
        if is_secret_path(path):
            raise ToolError("blocked: this looks like a secrets file and is never read")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ToolError("offset must be a non-negative integer")
        quoted = urllib.parse.quote(path)
        _, content_type, raw = self._get(f"/repos/{repo}/contents/{quoted}", "application/vnd.github.raw+json",
                                         MAX_DOWNLOAD_BYTES)
        if "json" in content_type.lower() and raw[:1] in (b"[", b"{"):
            try:
                if isinstance(json.loads(raw), list):
                    raise ToolError("this path is a directory; use list_files with a prefix")
            except ValueError:
                pass
        clipped = len(raw) > MAX_DOWNLOAD_BYTES
        raw = raw[:MAX_DOWNLOAD_BYTES]
        if b"\x00" in raw[:4000]:
            raise ToolError("binary file, not shown")
        text = raw.decode("utf-8", errors="replace")
        chunk = text[offset:offset + self.chunk_chars]
        end = offset + len(chunk)
        more = end < len(text)
        total = f"{len(text)}+" if clipped else str(len(text))
        footer = f"[{repo}:{path} chars {offset}-{end} of {total}" + (
            f"; more available, call again with offset={end}]" if more else "]")
        return redact(chunk) + "\n" + footer
