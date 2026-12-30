"""Serve the Gnome companion page on this computer.

Opened from here (not inside Claude), the page can talk to a model running
on this machine, such as Ollama, and saves to this browser.

With --outland PATH, the page's Workshop tab can also build and test that
OUTLAND checkout. The server only ever runs that one fixed job on that one
folder, and only for requests that carry the session token it hands to its
own page (other websites can neither read the token nor send the header
without a CORS preflight, which this server never approves).
"""

import functools
import http.server
import json
import secrets
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlparse

COMPANION = Path(__file__).resolve().parent.parent / "companion"
MAX_LINES = 5000


class Workshop:
    """One OUTLAND test run at a time, with its live output."""

    def __init__(self, repo, runner=None):
        from app import outland_tests

        self.tests = outland_tests
        self.repo = outland_tests.check_repo(repo)
        self.runner = runner or outland_tests.run
        self.lock = threading.Lock()
        self.lines = []
        self.dropped = 0
        self.state = "idle"
        self.report = None

    def start(self, build=True):
        with self.lock:
            if self.state == "running":
                return False
            self.lines, self.dropped, self.report, self.state = [], 0, None, "running"
        threading.Thread(target=self._run, args=(build,), daemon=True).start()
        return True

    def _say(self, line):
        with self.lock:
            self.lines.append(line)
            if len(self.lines) > MAX_LINES:
                cut = len(self.lines) - MAX_LINES
                del self.lines[:cut]
                self.dropped += cut

    def _run(self, build):
        try:
            report = self.runner(self.repo, build=build, on_line=self._say)
            path = self.tests.save(report)
            report = {**report, "id": path.stem}
        except Exception as error:  # report it to the page rather than dying silently
            report = {"ok": False, "verdict": f"The run stopped: {error}", "steps": [], "tests": None}
        with self.lock:
            self.report, self.state = report, "done"

    def status(self, since=0):
        with self.lock:
            start = max(0, since - self.dropped)
            return {
                "state": self.state,
                "next": self.dropped + len(self.lines),
                "lines": self.lines[start:],
                "report": self.report,
            }


class Handler(http.server.SimpleHTTPRequestHandler):
    token = ""
    workshop = None
    hosts = frozenset()

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def log_message(self, format, *args):
        pass

    def send_json(self, data, status=200):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def known_host(self):
        return self.headers.get("Host", "") in self.hosts  # guards against DNS rebinding

    def trusted(self):
        """Same-origin page with our token, addressed to our own host name."""
        if not self.known_host():
            return False
        origin = self.headers.get("Origin")
        if origin and urlparse(origin).netloc not in self.hosts:
            return False
        return secrets.compare_digest(self.headers.get("X-Gnome-Token", ""), self.token)

    def do_GET(self):
        url = urlparse(self.path)
        if not url.path.startswith("/api/"):
            return super().do_GET()
        if url.path == "/api/session":
            if not self.known_host():
                return self.send_json({"error": "unknown host"}, 403)
            # Readable only by same-origin pages: no CORS headers are ever sent.
            return self.send_json({
                "token": self.token,
                "outland": str(self.workshop.repo) if self.workshop else None,
            })
        if not self.trusted():
            return self.send_json({"error": "forbidden"}, 403)
        if not self.workshop:
            return self.send_json({"error": "start smash gnome with --outland PATH"}, 404)
        if url.path == "/api/outland/run":
            since = parse_qs(url.query).get("since", ["0"])[0]
            return self.send_json(self.workshop.status(int(since) if since.isdigit() else 0))
        if url.path == "/api/outland/history":
            return self.send_json(self.workshop.tests.history())
        return self.send_json({"error": "not found"}, 404)

    def do_POST(self):
        url = urlparse(self.path)
        if not self.trusted():
            return self.send_json({"error": "forbidden"}, 403)
        if url.path != "/api/outland/run":
            return self.send_json({"error": "not found"}, 404)
        if not self.workshop:
            return self.send_json({"error": "start smash gnome with --outland PATH"}, 404)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(min(length, 4096)) or b"{}")
        except ValueError:
            body = {}
        started = self.workshop.start(build=body.get("build", True) is not False)
        return self.send_json({"started": started}, 202 if started else 409)

    def do_OPTIONS(self):
        # Never approve cross-origin requests.
        self.send_response(403)
        self.end_headers()


def make_server(host="127.0.0.1", port=8765, directory=COMPANION, outland=None, runner=None):
    workshop = Workshop(outland, runner) if outland else None
    server = http.server.ThreadingHTTPServer((host, port), Handler)
    real_port = server.server_address[1]
    local = host in ("127.0.0.1", "localhost", "::1")
    names = {"localhost", "127.0.0.1", "[::1]"} if local else {host}
    handler = type("GnomeHandler", (Handler,), {
        "token": secrets.token_urlsafe(24),
        "workshop": workshop,
        "hosts": frozenset(f"{name}:{real_port}" for name in names),
    })
    server.RequestHandlerClass = functools.partial(handler, directory=str(directory))
    server.gnome_handler = handler
    return server


def serve(host="127.0.0.1", port=8765, outland=None):
    try:
        server = make_server(host, port, outland=outland)
    except ValueError as error:
        print(error)
        return 2
    url = f"http://{'localhost' if host in ('127.0.0.1', '::1') else host}:{server.server_address[1]}/"
    print(f"Your Gnome is at {url}")
    print("Brain tab: pick 'Local model'. With Ollama: ollama pull llama3.2, then")
    print("keep the default address http://localhost:11434/v1.")
    if server.gnome_handler.workshop:
        print(f"Workshop tab: builds and tests {server.gnome_handler.workshop.repo}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
