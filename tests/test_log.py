import logging
import sys

from utils.log import RedactingFormatter, redact

TOKEN = "123456789:AAEhBOweik9ai2o3_abcdefghijklmnopqrs"
SB = "sb_secret_AbCdEfGhIjKlMnOpQrStUv"
JWT = "eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.abcdefghijklmnop"


def test_redact_token_in_text():
    assert TOKEN not in redact(f"GET https://api.telegram.org/bot{TOKEN}/getMe")


def test_redact_supabase_keys():
    out = redact(f"key={SB} legacy={JWT}")
    assert SB not in out and JWT not in out


def test_traceback_is_redacted():
    try:
        raise RuntimeError(f"failed for {TOKEN}")
    except RuntimeError:
        record = logging.LogRecord("t", logging.ERROR, __file__, 1, "boom", None, sys.exc_info())
    assert TOKEN not in RedactingFormatter("%(message)s").format(record)


def test_redact_groq_key():
    key = "gsk_" + "A1b2C3d4E5f6G7h8I9j0K1l2"
    assert key not in redact(f"Authorization: Bearer {key}")
