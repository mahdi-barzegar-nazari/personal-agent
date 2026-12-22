"""The tools the agent may call. Read-only by construction: there is no tool that writes, sends or deletes."""
import json

from services.github import GitHubReader, ToolError

SPECS = [
    {"type": "function", "function": {
        "name": "list_files",
        "description": "List the files of an allowed GitHub repository (paths and sizes). Use prefix to narrow down.",
        "parameters": {"type": "object", "properties": {
            "repo": {"type": "string", "description": "owner/name; may be omitted when only one repo is allowed"},
            "prefix": {"type": "string", "description": "only paths starting with this, e.g. 'core/'"}}}}},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read a text file from an allowed repository. Long files come in chunks; pass offset to continue.",
        "parameters": {"type": "object", "properties": {
            "repo": {"type": "string", "description": "owner/name; may be omitted when only one repo is allowed"},
            "path": {"type": "string", "description": "file path inside the repo"},
            "offset": {"type": "integer", "description": "character offset to continue from (default 0)"}},
            "required": ["path"]}}},
]


class RepoTools:
    specs = SPECS

    def __init__(self, reader: GitHubReader):
        self.reader = reader

    def describe(self) -> str:
        return self.reader.describe()

    def call(self, name: str, arguments: dict):
        """Returns (ok, text, label). Never raises: failures become text the model can read."""
        label = name
        try:
            if name == "list_files":
                repo, prefix = arguments.get("repo"), arguments.get("prefix", "")
                label = f"list_files {self.reader.resolve_repo(repo)}" + (f" {prefix}" if prefix else "")
                return True, self.reader.list_files(repo, prefix), label
            if name == "read_file":
                repo, path, offset = arguments.get("repo"), arguments.get("path"), arguments.get("offset", 0)
                label = f"read_file {self.reader.resolve_repo(repo)}:{path}" + (f"@{offset}" if offset else "")
                return True, self.reader.read_file(repo, path, offset), label
            return False, f"unknown tool '{name}'; available: list_files, read_file", label
        except ToolError as exc:
            return False, f"error: {exc}", label
        except Exception as exc:  # a bug must not kill the run
            return False, f"error: unexpected {type(exc).__name__}", label


class NoTools:
    """Used when no repository is configured: the model can only answer from what it knows."""
    specs = []

    def describe(self) -> str:
        return "بدون ابزار"

    def call(self, name: str, arguments: dict):
        return False, "no tools are available", name
