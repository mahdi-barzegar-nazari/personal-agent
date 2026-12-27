"""Evidence gathering against a stub GitHub; no model is involved anywhere in this file."""
import json

from core.evidence import EvidenceBuilder
from services.github import GitHubReader
from tests.fakes import StubServer

FILES = {
    ".env.example": "TELEGRAM_BOT_TOKEN=\nSUPABASE_SECRET_KEY=\n",
    "config.py": "def problems(): ...\n" * 40,
    "app.py": "def app(environ, start_response): ...\n",
    "core/chat.py": "class Responder: ...\n",
    "docs/guide.md": "guide\n",
    "logo.png": "binary-ish",
    "deploy/.env": "SECRET=1\n",
    "big.txt": "x" * 100,
}
SIZES = {"big.txt": 500_000}


def stub():
    tree = {"tree": [{"path": p, "type": "blob", "size": SIZES.get(p, len(c))} for p, c in FILES.items()]}

    def responder(method, path, headers, body):
        if path == "/repos/me/proj":
            return 200, b'{"default_branch":"main"}'
        if path.startswith("/repos/me/proj/git/trees/"):
            return 200, json.dumps(tree).encode()
        if path.startswith("/repos/me/proj/contents/"):
            name = path[len("/repos/me/proj/contents/"):].replace("%2F", "/")
            if name in FILES:
                return 200, FILES[name].encode(), "text/plain"
        return 404, b"{}"
    return StubServer(responder)


def builder(server, **kw):
    reader = GitHubReader("t", ("me/proj",), base=server.url, chunk_chars=2500)
    return EvidenceBuilder(reader, "me/proj", **kw)


def test_core_files_come_first_then_what_the_draft_mentions():
    server = stub()
    try:
        ev = builder(server).build("Set SUPABASE_URL as in `.env.example`; the entry is core/chat.py and docs/guide.md.")
        assert ev.error == "" and ev.labels == [".env.example", "config.py", "app.py", "core/chat.py", "docs/guide.md"]
        assert "فهرست فایل‌های ریپو (8 فایل)" in ev.text and "[file: .env.example]" in ev.text
        assert "SUPABASE_SECRET_KEY" in ev.text
    finally:
        server.close()


def test_a_bare_file_name_is_resolved_when_it_is_unique():
    server = stub()
    try:
        ev = builder(server).build("see chat.py for details")
        assert "core/chat.py" in ev.labels
    finally:
        server.close()


def test_secrets_binaries_and_huge_files_are_never_read():
    server = stub()
    try:
        ev = builder(server).build("look at deploy/.env and logo.png and big.txt")
        assert not {"deploy/.env", "logo.png", "big.txt"} & set(ev.labels)
        assert "SECRET=1" not in ev.text
        paths = [r[1] for r in server.requests]
        assert not any("deploy" in p or "logo" in p or "big.txt" in p for p in paths if "/contents/" in p)
    finally:
        server.close()


def test_sizes_are_bounded():
    server = stub()
    try:
        ev = builder(server, per_file=300, max_chars=700, max_files=3, max_paths=3).build("config.py")
        assert "(+5 more)" in ev.text
        assert ev.text.count("[file: ") <= 3 and "وسط فایل" in ev.text
        assert len(ev.text) < 1800
    finally:
        server.close()


def test_failure_is_reported_not_raised():
    dead = StubServer(lambda m, p, h, b: (401, b"{}"))
    try:
        ev = builder(dead).build("x")
        assert ev.text == "" and "ToolError" in ev.error and "401" in ev.error
    finally:
        dead.close()


def test_dotfiles_and_relative_prefixes_in_the_draft_are_recognised():
    server = stub()
    try:
        ev = builder(server).build("Copy ./config.py and `.env.example` then run /core/chat.py.")
        assert ev.labels == [".env.example", "config.py", "app.py", "core/chat.py"]
    finally:
        server.close()


def test_missing_files_are_detected_without_false_alarms():
    from core.evidence import missing_files
    paths = {"README.md", "app.py", "sql/001.sql", ".env.example", "core/chat.py"}
    draft = ("pip install -r requirements.txt; cp .env.example .env; edit chat.py and sql/001.sql. "
             "Deploy to YOUR-PROJECT.vercel.app, e.g. clone https://github.com/me/personal-agent.git and add LICENSE.md")
    assert missing_files(draft, paths) == ["requirements.txt", "LICENSE.md"]


def test_unknown_setting_names_are_detected_only_when_there_is_something_to_compare():
    from core.evidence import unknown_names
    sources = "GROQ_MODEL=\nDAILY_WARN=400\nDEFAULT_MODELS = ()"
    assert unknown_names("Set GROQ_MODELS, GROQ_MODEL and DAILY_WARN. MIT. VERDICT.", sources) == ["GROQ_MODELS"]
    assert unknown_names("Set ANY_THING", "") == []


def test_names_defined_far_down_a_long_config_file_are_still_known():
    FILES["config.py"] = "# filler line\n" * 600 + "LATE_SETTING = 1\n"   # about 8,400 chars, several chunks
    server = stub()
    try:
        ev = builder(server).build("Use LATE_SETTING and FAKE_SETTING, see missing_file.py")
        assert ev.unknown_names == ["FAKE_SETTING"] and ev.missing_files == ["missing_file.py"]
    finally:
        FILES["config.py"] = "def problems(): ...\n" * 40
        server.close()


def test_evidence_lists_every_setting_including_commented_ones():
    from core.evidence import setting_names
    example = "TELEGRAM_BOT_TOKEN=\n# GITHUB_TOKEN=\n#  AGENT_MAX_STEPS=6\nplain text A_B not a setting"
    code = 'env.get("OWNER_TELEGRAM_ID", "")\n_env_int(env, "DAILY_WARN", 400)\nDEFAULT_MODELS = ()'
    assert setting_names(example, code) == ["AGENT_MAX_STEPS", "DAILY_WARN", "GITHUB_TOKEN", "OWNER_TELEGRAM_ID",
                                            "TELEGRAM_BOT_TOKEN"]
    server = stub()
    try:
        ev = builder(server).build("x")
        assert "همه‌ی متغیرهای تنظیمی پروژه" in ev.text and "SUPABASE_SECRET_KEY" in ev.text
    finally:
        server.close()


def test_many_mentioned_files_cannot_push_out_the_core_files():
    server = stub()
    try:
        ev = builder(server, max_files=4).build("docs/guide.md core/chat.py big.txt logo.png")
        assert ev.labels == [".env.example", "config.py", "app.py", "docs/guide.md"]
    finally:
        server.close()


def test_a_long_core_file_keeps_its_start_and_its_end():
    FILES["config.py"] = "FIRST_LINE\n" + "# filler line\n" * 600 + "LAST_CHECK\n"
    server = stub()
    try:
        ev = builder(server).build("x")
        assert "FIRST_LINE" in ev.text and "LAST_CHECK" in ev.text and "وسط فایل" in ev.text
        assert "app.py" in ev.labels and len(ev.text) < 4000
    finally:
        FILES["config.py"] = "def problems(): ...\n" * 40
        server.close()
