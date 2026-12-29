"""Before making the repository public: look for secrets anywhere in the git history.

  py scripts/check_history.py

Prints only the commit, the file and the KIND of match, never the value, so the output is safe to share.
"""
import re
import subprocess
import sys

PATTERNS = {
    "Groq key": r"gsk_[A-Za-z0-9]{20,}",
    "Tavily key": r"tvly-[A-Za-z0-9_-]{20,}",
    "Supabase secret": r"sb_secret_[A-Za-z0-9_-]{15,}",
    "GitHub token": r"github_pat_[A-Za-z0-9_]{20,}|ghp_[A-Za-z0-9]{30,}",
    "bot token": r"\d{6,12}:[A-Za-z0-9_-]{30,}",
    "JWT": r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}",
    "timer secret": r"'X-Tick-Secret', '(?!PUT_)[A-Za-z0-9_-]{16,}'",
}


def scan(lines) -> list:
    """Sorted (commit, file, kind) from the output of `git log -p --format=commit:%h`."""
    found, commit, path = set(), "?", "?"
    for line in lines:
        if line.startswith("commit:"):
            commit = line[7:].strip()
        elif line.startswith("diff --git "):
            path = line.rstrip().rsplit(" b/", 1)[-1]
            name = path.rsplit("/", 1)[-1]
            if name.startswith(".env") and name != ".env.example":
                found.add((commit, path, "environment file"))
        else:
            for kind, pattern in PATTERNS.items():
                if re.search(pattern, line):
                    found.add((commit, path, kind))
    return sorted(found)


def main() -> int:
    run = subprocess.run(["git", "log", "--all", "-p", "--no-color", "--format=commit:%h"],
                         capture_output=True, encoding="utf-8", errors="replace")
    if run.returncode != 0:
        print("git failed:", run.stderr.strip()[:300])
        return 2
    found = scan(run.stdout.splitlines())
    for commit, path, kind in found:
        note = "  (test file: probably a fake value)" if path.startswith("tests/") else ""
        print(f"{commit}  {path}  ->  {kind}{note}")
    real = [item for item in found if not item[1].startswith("tests/")]
    print("CLEAN: nothing found outside tests." if not real else f"CHECK: {len(real)} match(es) outside tests.")
    return 1 if real else 0


if __name__ == "__main__":
    sys.exit(main())
