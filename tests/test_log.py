import logging

from utils.log import RedactingFormatter, redact

TOKEN = "123456789:AAEhBOweik9ai2o3_abcdefghijklmnopqrs"


def test_redact_token_in_text():
    assert TOKEN not in redact(f"GET https://api.telegram.org/bot{TOKEN}/getMe")


def test_traceback_is_redacted():
    try:
        raise RuntimeError(f"failed for {TOKEN}")
    except RuntimeError:
        import sys
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    assert TOKEN not in RedactingFormatter("%(message)s").format(record)
