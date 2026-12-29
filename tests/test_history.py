"""The history check names the place and the kind of a secret, never its value."""
from scripts.check_history import scan


def test_history_scan_reports_kind_and_place_only():
    key = "gsk_" + "a1" * 15
    found = scan(["commit:abc123", "diff --git a/x.py b/x.py", f"+KEY = '{key}'", "diff --git a/.env b/.env", "+A=1",
                  "diff --git a/.env.example b/.env.example", "+GROQ_API_KEYS="])
    assert found == [("abc123", ".env", "environment file", ""),
                     ("abc123", "x.py", "Groq key", "34 characters, 6 different")]
    assert key not in str(found)
    token = "123456:" + "Ab" * 18
    hint = scan([f"+t = '{token}'"])[0][3]
    assert hint == "bot id 123456, 36 characters, 2 different"
