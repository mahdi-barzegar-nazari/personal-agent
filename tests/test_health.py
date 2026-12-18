import urllib.request

from services.health_server import start_in_background


def test_healthz_returns_200():
    server = start_in_background(0)  # port 0 = any free port
    try:
        port = server.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=5) as r:
            assert r.status == 200 and r.read() == b"ok"
    finally:
        server.shutdown()
