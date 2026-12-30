import threading
import urllib.request

from app.gnome_server import COMPANION, make_server


def test_serves_companion_page():
    server = make_server(port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        port = server.server_address[1]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as response:
            body = response.read().decode()
            assert response.headers["Cache-Control"] == "no-store"
        assert "<title>Gnome</title>" in body
    finally:
        server.shutdown()
        server.server_close()


def test_companion_dir_exists():
    assert (COMPANION / "index.html").is_file()
