"""Serve the Gnome companion page on this computer.

Opened from here (not inside Claude), the page can talk to a model running
on this machine, such as Ollama, and saves to this browser.
"""

import functools
import http.server
from pathlib import Path

COMPANION = Path(__file__).resolve().parent.parent / "companion"


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, format, *args):
        pass


def make_server(host="127.0.0.1", port=8765, directory=COMPANION):
    handler = functools.partial(Handler, directory=str(directory))
    return http.server.ThreadingHTTPServer((host, port), handler)


def serve(host="127.0.0.1", port=8765):
    server = make_server(host, port)
    url = f"http://{'localhost' if host in ('127.0.0.1', '::1') else host}:{server.server_address[1]}/"
    print(f"Your Gnome is at {url}")
    print("Brain tab: pick 'Local model'. With Ollama: ollama pull llama3.2, then")
    print("keep the default address http://localhost:11434/v1.")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
