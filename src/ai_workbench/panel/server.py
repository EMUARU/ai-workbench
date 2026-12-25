"""Serves the phone panel on this machine only; Tailscale Serve brings it to the phone.

Who gets in (``allowed``): Tailscale Serve adds ``Tailscale-User-Login`` for tailnet users,
removes any the visitor sent, and adds nothing for public Funnel traffic or tagged devices
(https://tailscale.com/docs/features/tailscale-serve, read 2026-12-25). So a request with
the owner's login is let in; one that came through any proxy without it is not; and one
without proxy headers must be addressed to this machine by its own name.

Only the records are guarded. The page itself holds no data and opens for anyone who
reaches it, because it has to run to delete the copy a phone kept when access ends.

GET only, a fixed list of files, no directory lookups, nothing to write to.
"""

from __future__ import annotations

import hashlib
import json
import sys
import threading
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ai_workbench.panel import view
from ai_workbench.secretary.config import SecretaryConfig

STATIC = Path(__file__).with_name("static")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/model.js": ("model.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
    "connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
LOGIN = "tailscale-user-login"
KEEP_S = 15.0  # several looks in a row read the records once


def check(cfg: SecretaryConfig) -> None:
    """Raise ValueError, in words, when a ``[panel]`` setting cannot work."""
    port, login = cfg.panel_port, cfg.panel_owner_login
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("panel_port 要是 1 到 65535 的整數")
    if not isinstance(login, str):
        raise ValueError("panel_owner_login 要是文字")
    if not isinstance(cfg.ntfy_click, str):
        raise ValueError("ntfy_click 要是文字")
    try:
        ZoneInfo(cfg.timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValueError("timezone 不認得，例如 Asia/Taipei") from exc


def _file(path: str) -> bytes:
    body = (STATIC / FILES[path][0]).read_bytes()
    if path != "/sw.js":
        return body
    # The kept copy of the page is named after its content, so the phone replaces the
    # whole set when any file changes and never mixes old files with new ones.
    digest = hashlib.sha256()
    for name, _ in FILES.values():
        digest.update((STATIC / name).read_bytes())
    return body.replace(b"__VERSION__", digest.hexdigest()[:16].encode())


def allowed(headers: Mapping[str, str], owner: str) -> bool:
    h = {k.lower(): v for k, v in headers.items()}
    if any(k.startswith(("tailscale-", "x-forwarded-")) or k == "forwarded" for k in h):
        login = h.get(LOGIN, "").strip()
        return bool(owner.strip()) and login.casefold() == owner.strip().casefold()
    try:
        host = urlsplit("//" + h.get("host", "")).hostname
    except ValueError:
        return False
    return host in ("localhost", "127.0.0.1")


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    server_version = "panel"
    sys_version = ""
    timeout = 15  # a silent connection does not hold a thread

    def do_GET(self) -> None:  # noqa: N802 - name set by http.server
        path = self.path.split("?", 1)[0]
        if path == "/api/state":
            if not allowed(self.headers, self.server.owner):
                self._send(HTTPStatus.FORBIDDEN, "這個小窗只給主人看。".encode())
                return
            try:
                body = self.server.state()
            except Exception as exc:  # noqa: BLE001 - never show the inside
                print(f"panel: {type(exc).__name__}", file=sys.stderr, flush=True)
                self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "現在讀不到。".encode())
                return
            self._send(HTTPStatus.OK, body, "application/json; charset=utf-8")
        elif path in FILES:
            self._send(HTTPStatus.OK, _file(path), FILES[path][1], "no-cache")
        else:
            self._send(HTTPStatus.NOT_FOUND, "沒有這一頁。".encode())

    def _send(
        self,
        status: HTTPStatus,
        body: bytes,
        kind: str = "text/plain; charset=utf-8",
        cache: str = "no-store",
    ) -> None:
        self.send_response(status)
        for name, value in (
            ("Content-Type", kind),
            ("Content-Length", str(len(body))),
            ("Cache-Control", cache),
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
        ):
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_: object) -> None:
        """No access log: it would only record when the owner looks."""


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows "reuse" lets a second program take the same port; elsewhere it only
    # allows a quick restart.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, cfg: SecretaryConfig, port: int, clock: Callable[[], datetime]) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.cfg, self.clock, self.owner = cfg, clock, cfg.panel_owner_login
        self._lock = threading.Lock()
        self._kept = (float("-inf"), b"")

    def handle_error(self, request: object, client_address: object) -> None:
        """One line, no traceback: usually a phone that went to sleep mid-answer."""
        print(f"panel: {type(sys.exc_info()[1]).__name__}", file=sys.stderr, flush=True)

    def state(self) -> bytes:
        with self._lock:
            made, body = self._kept
            if time.monotonic() - made > KEEP_S:
                data = view.snapshot(self.cfg, self.clock())
                body = json.dumps(data, ensure_ascii=False).encode(errors="replace")
                self._kept = (time.monotonic(), body)
            return body


def make(
    cfg: SecretaryConfig, port: int, clock: Callable[[], datetime] | None = None
) -> ThreadingHTTPServer:
    tz = ZoneInfo(cfg.timezone)
    return _Server(cfg, port, clock or (lambda: datetime.now(tz)))
