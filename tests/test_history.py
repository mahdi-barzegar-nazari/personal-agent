"""The history check names the place and the kind of a secret, never its value."""
from scripts.check_history import scan


def test_history_scan_reports_kind_and_place_only():
    key = "gsk_" + "a1" * 15
    found = scan(["commit:abc123", "diff --git a/x.py b/x.py", f"+KEY = '{key}'", "diff --git a/.env b/.env", "+A=1",
                  "diff --git a/.env.example b/.env.example", "+GROQ_API_KEYS="])
    assert found == [("abc123", ".env", "environment file"), ("abc123", "x.py", "Groq key")]
    assert key not in str(found)
