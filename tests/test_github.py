"""GitHub reader against a local stub of the GitHub API (no real network)."""
import json

import pytest

from services import github
from services.github import GitHubReader, ToolError, clean_path, is_secret_path
from tests.fakes import StubServer

TREE = {"truncated": False, "tree": [
    {"path": "README.md", "type": "blob", "size": 120},
    {"path": "core", "type": "tree"},
    {"path": "core/chat.py", "type": "blob", "size": 4000},
    {"path": "core/agent.py", "type": "blob", "size": 5000},
    {"path": "tests/test_x.py", "type": "blob", "size": 300},
]}


def api(files=None, tree=TREE):
    files = files or {}

    def responder(method, path, headers, body):
        if path == "/repos/me/proj":
            return 200, json.dumps({"default_branch": "main"}).encode()
        if path == "/repos/me/proj/git/trees/main?recursive=1":
            return 200, json.dumps(tree).encode()
        if path.startswith("/repos/me/proj/contents/"):
            name = path[len("/repos/me/proj/contents/"):]
            if name in files:
                data, ctype = files[name]
                return 200, data, ctype
        return 404, b"{}"
    return StubServer(responder)


def reader(stub, repos=("me/proj",)):
    return GitHubReader("ghp_TESTTOKEN", repos, base=stub.url)


def test_list_files_sorted_filtered_and_authenticated():
    stub = api()
    try:
        out = reader(stub).list_files("me/proj", "core/")
        assert "core/agent.py  (5000 bytes)" in out and "core/chat.py" in out
        assert "README.md" not in out and "tests/" not in out and "2 file(s)" in out
        lowered = {k.lower(): v for k, v in stub.requests[0][2].items()}
        assert lowered["authorization"] == "Bearer ghp_TESTTOKEN" and "github" in lowered["accept"]
    finally:
        stub.close()


def test_single_allowed_repo_is_the_default_and_others_are_refused_before_any_request():
    stub = api()
    try:
        r = reader(stub)
        assert "me/proj @ main" in r.list_files(None)
        n = len(stub.requests)
        with pytest.raises(ToolError) as exc:
            r.list_files("evil/other")
        assert "not allowed" in str(exc.value) and len(stub.requests) == n
        with pytest.raises(ToolError):
            reader(stub, repos=("me/proj", "me/two")).list_files(None)  # ambiguous: must name the repo
    finally:
        stub.close()


def test_listing_is_capped():
    big = {"tree": [{"path": f"f{i:04d}.txt", "type": "blob", "size": 1} for i in range(github.MAX_LISTED + 50)]}
    stub = api(tree=big)
    try:
        out = reader(stub).list_files(None)
        assert out.count(".txt") == github.MAX_LISTED and "only the first" in out
    finally:
        stub.close()


def test_read_file_returns_text_with_a_position_footer():
    stub = api({"core/chat.py": (b"print('hi')\n", "text/plain")})
    try:
        out = reader(stub).read_file(None, "/core/chat.py")
        assert out.startswith("print('hi')") and "chars 0-12 of 12" in out
        accept = {k.lower(): v for k, v in stub.requests[0][2].items()}["accept"]
        assert "raw" in accept
    finally:
        stub.close()


def test_long_files_come_in_chunks_with_a_continue_hint():
    text = ("x" * 100 + "\n") * 300  # 30,300 chars
    stub = api({"big.txt": (text.encode(), "text/plain")})
    try:
        first = reader(stub).read_file(None, "big.txt")
        assert f"chars 0-{github.READ_CHUNK_CHARS} of 30300" in first and f"offset={github.READ_CHUNK_CHARS}" in first
        last = reader(stub).read_file(None, "big.txt", offset=24000)
        assert "of 30300]" in last and "more available" not in last
    finally:
        stub.close()


def test_binary_directory_missing_and_forbidden_files_become_readable_errors():
    stub = api({"logo.png": (b"\x89PNG\x00\x00data", "application/octet-stream"),
                "core": (json.dumps([{"name": "chat.py"}]).encode(), "application/json")})
    try:
        r = reader(stub)
        with pytest.raises(ToolError) as exc:
            r.read_file(None, "logo.png")
        assert "binary" in str(exc.value)
        with pytest.raises(ToolError) as exc:
            r.read_file(None, "core")
        assert "directory" in str(exc.value)
        with pytest.raises(ToolError) as exc:
            r.read_file(None, "nope.py")
        assert "not found" in str(exc.value)
    finally:
        stub.close()


def test_secret_looking_files_and_bad_paths_never_reach_the_network():
    stub = api()
    try:
        r = reader(stub)
        for bad in (".env", "config/.env.production", "keys/server.pem", "id_rsa", "a/../../etc/passwd", "~/x", ""):
            with pytest.raises(ToolError):
                r.read_file(None, bad)
        assert stub.requests == []
        assert not is_secret_path(".env.example") and is_secret_path("deploy/.env")
        assert clean_path("/core/chat.py") == "core/chat.py"
    finally:
        stub.close()


def test_secrets_inside_a_file_are_redacted_before_the_model_sees_them():
    leaked = b"GROQ=gsk_ABCDEFGHIJKLMNOPQRSTUVWX and sb_secret_AbCdEfGhIjKlMnOpQr"
    stub = api({"notes.txt": (leaked, "text/plain")})
    try:
        out = reader(stub).read_file(None, "notes.txt")
        assert "gsk_ABCDEF" not in out and "sb_secret_AbCd" not in out and "[REDACTED]" in out
    finally:
        stub.close()


def test_github_refusals_never_mention_the_token():
    stub = StubServer(lambda m, p, h, b: (401, b'{"message":"Bad credentials"}'))
    try:
        with pytest.raises(ToolError) as exc:
            reader(stub).list_files(None)
        assert "401" in str(exc.value) and "ghp_TESTTOKEN" not in str(exc.value)
    finally:
        stub.close()


def test_unfiltered_listing_starts_with_a_folder_map_but_a_prefixed_one_does_not():
    stub = api()
    try:
        full = reader(stub).list_files(None)
        assert "top-level folders: core/ (2 files), tests/ (1 files)" in full
        assert "top-level folders" not in reader(stub).list_files(None, "core/")
    finally:
        stub.close()


def test_check_reports_each_allowed_repo():
    stub = api()
    try:
        results = reader(stub, repos=("me/proj", "me/missing")).check()
        assert results[0][:2] == ("me/proj", True) and "main" in results[0][2]
        assert results[1][:2] == ("me/missing", False) and "not found" in results[1][2]
    finally:
        stub.close()


def test_chunk_size_can_be_made_smaller_for_the_duo():
    text = ("y" * 100 + "\n") * 120  # 12,120 chars
    stub = api({"f.txt": (text.encode(), "text/plain")})
    try:
        small = GitHubReader("t", ("me/proj",), base=stub.url, chunk_chars=5000)
        out = small.read_file(None, "f.txt")
        assert "chars 0-5000 of 12120" in out and "offset=5000" in out
    finally:
        stub.close()


def test_file_paths_returns_every_file_with_its_size():
    stub = api()
    try:
        assert reader(stub).file_paths() == [("README.md", 120), ("core/agent.py", 5000), ("core/chat.py", 4000),
                                              ("tests/test_x.py", 300)]
    finally:
        stub.close()
