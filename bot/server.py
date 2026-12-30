"""Shows the window: a page that only this computer can open."""
import json
import os
import secrets
import shutil
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

import cv2

from . import config, update
from .config import ConfigError
from .studio import Studio, picture_path

PAGE = Path(__file__).parent / "web"
BIGGEST = 60_000_000  # bytes in one request. Only an import comes near it
RUNNING = config.ROOT / ".window.json"  # where the open window is, while there is one
TYPES = {".html": "text/html", ".css": "text/css", ".js": "text/javascript",
         ".svg": "image/svg+xml"}
REQUESTS = {name for name in vars(Studio) if not name.startswith("_")} - {
    "log", "changed", "pulse"}


class Window(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, studio):
        super().__init__(("127.0.0.1", 0), Handler)
        self.studio, self.key = studio, secrets.token_urlsafe(24)
        self.pages, self.closed_at, self.lost_at = 0, None, time.monotonic()
        self.count_lock = threading.Lock()

    def server_bind(self):
        # The usual one looks up this computer's name on the network, which can take long.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    @property
    def port(self):
        return self.server_address[1]

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/?key={self.key}"

    def page(self, by):
        with self.count_lock:
            self.pages += by
            if self.pages:
                self.closed_at = None
            else:
                self.lost_at = time.monotonic()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], ConnectionError):  # a closed page is normal
            super().handle_error(request, client_address)

    def finished(self):
        """Was the window closed? A page that a browser put to sleep does not count."""
        if self.pages:
            return False
        now = time.monotonic()
        if self.closed_at and now - self.closed_at > 3:  # not just a reload
            return True
        return not self.studio.engine.running and now - self.lost_at > 120


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, body, kind="application/json", status=200, **headers):
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind if "image" in kind else f"{kind}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; "
                         "style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
        for name, value in {"Cache-Control": "no-store", **headers}.items():
            self.send_header(name.replace("_", "-"), value)
        self.end_headers()
        self.wfile.write(body)

    def allowed(self):
        """Other websites and other users must not be able to press buttons here."""
        if self.headers.get("Host") != f"127.0.0.1:{self.server.port}":
            return False
        wanted = f"obelisk{self.server.port}={self.server.key}"
        cookies = (self.headers.get("Cookie") or "").split("; ")
        return any(secrets.compare_digest(c.encode(), wanted.encode()) for c in cookies)

    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path == "/" and parse_qs(url.query).get("key") == [self.server.key]:
            self.send(b"", "text/html", 303, Location="/", Set_Cookie=(
                f"obelisk{self.server.port}={self.server.key}; HttpOnly; SameSite=Strict; Path=/"))
        elif not self.allowed():
            self.send(b"Start the bot again to open this window.", "text/plain", 403)
        elif path == "/events":
            self.events()
        elif path.startswith("/shot/"):
            self.shot(path)
        elif path.startswith("/picture/"):
            try:
                self.send(picture_path(path[len("/picture/"):]).read_bytes(), "image/png")
            except (ConfigError, OSError):
                self.send(b"", "text/plain", 404)
        else:
            file = PAGE / (path.strip("/") or "index.html")
            if file.parent == PAGE and file.suffix in TYPES and file.is_file():
                self.send(file.read_bytes(), TYPES[file.suffix])
            else:
                self.send(b"", "text/plain", 404)

    def shot(self, path):
        studio = self.server.studio
        try:
            wanted, index = (int(n) for n in path[len("/shot/"):].split("/"))
            shots = studio.shots
            if wanted != studio.shots_id or index < 0:
                raise IndexError
            img = shots[index]
        except (ValueError, IndexError):
            self.send(b"", "text/plain", 404)
            return
        data = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
        self.send(data, "image/jpeg", Cache_Control="private, max-age=600")

    def events(self):
        """A line that stays open and brings news. When it breaks, the page is gone."""
        studio, last, seen, spoke = self.server.studio, None, 0, 0
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.server.page(+1)
        try:
            while True:
                news, pulse = "", studio.pulse()
                if pulse != last:
                    news, last = f"event: pulse\ndata: {json.dumps(pulse)}\n\n", pulse
                lines = studio._lines_after(seen)
                if lines:
                    news += f"event: lines\ndata: {json.dumps(lines)}\n\n"
                    seen = lines[-1]["id"]
                if news or time.monotonic() - spoke > 2:
                    self.wfile.write((news or ": still here\n\n").encode())
                    self.wfile.flush()
                    spoke = time.monotonic()
                time.sleep(0.2)
        except OSError:
            pass
        finally:
            self.server.page(-1)

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length > BIGGEST:
            self.close_connection = True  # the rest of it is never read
            self.send({"error": "This file is too big"}, status=413)
            return
        body = self.rfile.read(length)
        # Forms on other websites cannot send this kind of content.
        if not self.allowed() or self.headers.get("Content-Type") != "application/json":
            self.send({"error": "not allowed"}, status=403)
            return
        name = self.path[len("/api/"):] if self.path.startswith("/api/") else ""
        if name == "bye":
            self.server.closed_at = time.monotonic()
            self.send({})
            return
        if name not in REQUESTS:
            self.send({"error": "unknown request"}, status=404)
            return
        try:
            answer = getattr(self.server.studio, name)(**json.loads(body or b"{}"))
            self.send(answer or {})
        except Exception as error:
            if not isinstance(error, (ConfigError, RuntimeError)):
                self.server.studio.log(f"{name} failed: {error!r}")
            self.send({"error": str(error)}, status=400)


def app_browser():
    """Edge or Chrome, which can show a page as a window of its own."""
    places = {
        "win32": [Path(os.environ.get(v, "C:/")) / p for p in
                  ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe")
                  for v in ("ProgramFiles", "ProgramFiles(x86)", "LocalAppData")],
        "darwin": [Path("/Applications") / p for p in
                   ("Google Chrome.app/Contents/MacOS/Google Chrome",
                    "Microsoft Edge.app/Contents/MacOS/Microsoft Edge")],
    }.get(sys.platform, [])
    for path in places:
        if path.is_file():
            return str(path)
    return next(filter(None, map(shutil.which, ("google-chrome", "chromium", "microsoft-edge"))),
                None)


def show(url):
    browser = app_browser()
    if browser:
        try:
            subprocess.Popen([browser, f"--app={url}", "--window-size=1280,900"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        except OSError:
            pass
    webbrowser.open(url)


def already_open():
    """The address of a window that is open already, so there are never two bots."""
    try:
        url = config.read_json(RUNNING)["url"]
        urllib.request.urlopen(url.split("?")[0], timeout=2)
    except urllib.error.HTTPError as error:
        return url if error.code == 403 else None  # it answers, and wants the key
    except (OSError, ConfigError, KeyError, ValueError):
        return None
    return url


def run(open_page=True):
    url = already_open()
    if url:
        print("The bot is open already, showing that window")
        show(url)
        return
    window = Window(Studio())
    RUNNING.touch(mode=0o600)
    config.write_json(RUNNING, {"url": window.url})
    RUNNING.chmod(0o600)
    threading.Thread(target=window.serve_forever, daemon=True).start()
    print(f"Obelisk Bot is open at {window.url}\nClose the window or press Ctrl+C to quit")
    if open_page:
        show(window.url)
    for job in (update.tidy, window.studio._look_for_update):
        threading.Thread(target=job, daemon=True).start()
    try:
        while not window.finished() and not window.studio.closing:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    session = window.studio.engine.session
    window.studio.engine.stop()
    if window.studio.recorder:
        window.studio.recorder.stop()
    if session and session.thread:
        session.thread.join(5)
    RUNNING.unlink(missing_ok=True)
