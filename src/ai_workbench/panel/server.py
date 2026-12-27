"""Serves the phone panel on this machine only; Tailscale Serve brings it to the phone.

Who gets in (``allowed``): Tailscale Serve adds ``Tailscale-User-Login`` for tailnet users,
removes any the visitor sent, and adds nothing for public Funnel traffic or tagged devices
(https://tailscale.com/docs/features/tailscale-serve, read 2026-12-25). So a request with
the owner's login is let in; one that came through any proxy without it is not; and one
without proxy headers must be addressed to this machine by its own name.

Only the records are guarded. The page itself holds no data and opens for anyone who
reaches it, because it has to run to delete the copy a phone kept when access ends.

A fixed list of files, no directory lookups. The records are only read. With
``panel_chat`` on, three addresses take a POST: say something in the chat, stop the
answer, and turn a recording into words (``chat.py``). A web page the owner happens to
open must not be able to use them: ``ours`` asks for a header that only our own page can
send.
"""

from __future__ import annotations

import hashlib
import json
import socket
import sys
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import suppress
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ai_workbench.panel import chat, facts, files, find, pins, private, tasks, view
from ai_workbench.panel.gateway import GatewayError
from ai_workbench.secretary import cards
from ai_workbench.secretary.config import SecretaryConfig

STATIC = Path(__file__).with_name("static")
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.css": ("app.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/chat.js": ("chat.js", "text/javascript; charset=utf-8"),
    "/photos.js": ("photos.js", "text/javascript; charset=utf-8"),
    "/find.js": ("find.js", "text/javascript; charset=utf-8"),
    "/files.js": ("files.js", "text/javascript; charset=utf-8"),
    "/kept.js": ("kept.js", "text/javascript; charset=utf-8"),
    "/voice.js": ("voice.js", "text/javascript; charset=utf-8"),
    "/draw.js": ("draw.js", "text/javascript; charset=utf-8"),
    "/private": ("private.html", "text/html; charset=utf-8"),
    "/private.js": ("private.js", "text/javascript; charset=utf-8"),
    "/model.js": ("model.js", "text/javascript; charset=utf-8"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/icon.svg": ("icon.svg", "image/svg+xml"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; "
    "connect-src 'self'; manifest-src 'self'; worker-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
LOGIN = "tailscale-user-login"
KEEP_S = 15.0  # several looks in a row read the records once
MAX_BODY = 100_000  # bytes: chat.MAX_SEND characters fit
MAX_FILES_BODY = MAX_BODY + chat.MAX_ALL * 4 // 3  # as base64
MAX_SOUND_BODY = MAX_BODY + chat.MAX_SOUND * 4 // 3
FOUND = ("found", "things", "near", "when", "full", "messages", "older", "newer")  # find.py
ROOM = ("token", "minutes", "how", "set", "keys", "seconds")  # private.py
ROOM_ACTS = ("ask", "open", "pin", "key", "lock", "touch", "send", "stop", "past", "go", "forget")
PIECE = 16_384  # bytes written at a time, so a slow phone only has to keep moving
MAX_OPEN = 4  # chats held open at once; a new one closes the oldest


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
    chat.check(cfg)
    private.check(cfg)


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
    try:
        host = urlsplit("//" + h.get("host", "")).hostname or ""
    except ValueError:
        return False
    if any(k.startswith(("tailscale-", "x-forwarded-")) or k == "forwarded" for k in h):
        # A page on a name that was turned towards this machine (DNS rebinding) can write
        # these headers itself, but not the name it was opened with.
        login = h.get(LOGIN, "").strip()
        known = bool(owner.strip()) and login.casefold() == owner.strip().casefold()
        return known and host.endswith(".ts.net")
    return host in ("localhost", "127.0.0.1")


def ours(headers: Mapping[str, str]) -> bool:
    """Whether our own page sent this. Another site cannot add ``X-Panel`` without asking
    first (a CORS preflight), and nothing here answers such a question."""
    h = {k.lower(): v for k, v in headers.items()}
    kind = h.get("content-type", "").split(";")[0].strip().lower()
    site = h.get("sec-fetch-site", "same-origin")
    return h.get("x-panel") == "1" and kind == "application/json" and site == "same-origin"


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
        elif path in ("/api/card", "/api/card/spent") and self.server.cfg.panel_cards:
            if allowed(self.headers, self.server.owner):
                self._card(path.endswith("/spent"))
            else:
                self._send(HTTPStatus.FORBIDDEN, "這個小窗只給主人看。".encode())
        elif path == "/api/chat" and self.server.cfg.panel_chat:
            home = self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
            if home and allowed(self.headers, self.server.owner):
                self._follow()
            else:
                self._send(HTTPStatus.FORBIDDEN, "這個小窗只給主人看。".encode())
        elif path == "/api/file" and self.server.cfg.panel_chat:
            home = self.headers.get("Sec-Fetch-Site", "same-origin") == "same-origin"
            if home and allowed(self.headers, self.server.owner):
                self._file()
            else:
                self._send(HTTPStatus.FORBIDDEN, "這個小窗只給主人看。".encode())
        elif path in FILES:
            self._send(HTTPStatus.OK, _file(path), FILES[path][1], "no-cache")
        else:
            self._send(HTTPStatus.NOT_FOUND, "沒有這一頁。".encode())

    def do_POST(self) -> None:  # noqa: N802 - name set by http.server
        self.close_connection = True
        acts = {
            "/api/chat/send": (chat.send, MAX_FILES_BODY),
            "/api/chat/stop": (chat.stop, MAX_BODY),
            "/api/chat/find": (find.find, MAX_BODY),
            "/api/chat/around": (find.around, MAX_BODY),
            "/api/files": (files.listing, MAX_BODY),
            "/api/facts": (facts.listing, MAX_BODY),
            "/api/fact": (facts.change, MAX_BODY),
            "/api/chat/hear": (chat.hear, MAX_SOUND_BODY),
            "/api/chat/ready": (chat.ready, MAX_BODY),
            "/api/chat/aloud": (chat.aloud, MAX_BODY),
            "/api/chat/wake": (chat.wake, MAX_BODY),
            "/api/task": (self.server.task, MAX_BODY),
            "/api/pin": (self.server.pin, MAX_BODY),
        }
        if self.server.cfg.panel_private != "off":
            room = self.server.room
            acts |= {f"/api/private/{a}": (getattr(room, a), MAX_BODY) for a in ROOM_ACTS}
            acts["/api/private/follow"] = (room.follow, MAX_BODY)
        act, most = acts.get(self.path, (None, MAX_BODY))
        # Read before anything is refused: closing with unread bytes resets the connection,
        # and the answer can be lost with it. A body that is too long stays unread.
        size = self.headers.get("Content-Length", "")
        mine = allowed(self.headers, self.server.owner) and ours(self.headers)
        most = most if mine else MAX_BODY
        fits = size.isascii() and size.isdigit() and len(size) < 9 and int(size) <= most
        raw = self.rfile.read(int(size)) if fits else b""
        if act is None or not (self.server.cfg.panel_chat or self.path == "/api/task"):
            self._say(HTTPStatus.METHOD_NOT_ALLOWED, "bad")
        elif not mine:
            self._say(HTTPStatus.FORBIDDEN, "owner")
        elif act is chat.send and not fits and size.isascii() and size.isdigit():
            self._say(HTTPStatus.CONFLICT, "big")
        else:
            try:
                body = json.loads(raw)
                long = len(raw) > MAX_BODY and act is chat.send
                some = isinstance(body, dict) and (body.get("photos") or body.get("files"))
                if long and not some:
                    raise ValueError
            except (ValueError, RecursionError):
                self._say(HTTPStatus.BAD_REQUEST, "bad")
                return
            if self.path == "/api/private/follow":
                return self._follow_private(body)
            try:
                inside = self.path.startswith("/api/private/")
                got = act(body) if inside else act(self.server.cfg, body)
            except chat.ChatError as exc:
                self._say(HTTPStatus.CONFLICT, exc.why)
            except GatewayError as exc:
                # Not known whether it arrived; the page asks again with the same id.
                print(f"panel: chat: {exc}", file=sys.stderr, flush=True)
                self._say(HTTPStatus.SERVICE_UNAVAILABLE, "away")
            else:
                self._say(
                    HTTPStatus.OK,
                    "",
                    **{
                        k: got[k]
                        for k in (
                            "text",
                            "sound",
                            "id",
                            "facts",
                            "topics",
                            "items",
                            "more",
                            *FOUND,
                            *ROOM,
                        )
                        if k in got
                    },
                )

    def _say(self, status: HTTPStatus, why: str, **more: object) -> None:
        self._send(
            status, json.dumps({"why": why} | more).encode(), "application/json; charset=utf-8"
        )

    def _card(self, spent: bool) -> None:
        """One card, or what OpenClaw counted for it: asked for apart, because it may be slow."""
        cid = parse_qs(urlsplit(self.path).query).get("id", [""])[0]
        try:
            found = view.card(self.server.cfg, cid) if cards.ID.fullmatch(cid) else None
        except Exception as exc:  # noqa: BLE001 - never show the inside
            print(f"panel: card: {type(exc).__name__}", file=sys.stderr, flush=True)
            return self._say(HTTPStatus.INTERNAL_SERVER_ERROR, "broken")
        if found is None:
            return self._say(HTTPStatus.NOT_FOUND, "gone")
        if spent:
            try:
                found = chat.spent(self.server.cfg, cid)
            except (GatewayError, OSError):
                found = None
        body = json.dumps(found, ensure_ascii=False).encode(errors="replace")
        self._send(HTTPStatus.OK, body, "application/json; charset=utf-8")

    def _file(self) -> None:
        """One file of the chief's, always to be saved and never shown as a page: it could
        be HTML, and would then act as this page."""
        asked = parse_qs(urlsplit(self.path).query)
        card, fid = (asked.get(k, [""])[0] for k in ("card", "id"))
        self.close_connection = True
        begun = False
        try:
            with files.opened(self.server.cfg, card, fid) as f:
                named = ("Content-Disposition", f"attachment; filename*=UTF-8''{quote(f.name)}")
                self._head(
                    HTTPStatus.OK, f.kind, "no-store", ("Content-Length", str(f.size)), named
                )
                begun = True
                while piece := f.body.read(PIECE):
                    self.wfile.write(piece)
        except chat.ChatError:
            self._send(HTTPStatus.NOT_FOUND, "這個檔案不在了。".encode())
        except (GatewayError, OSError) as exc:
            if not begun:  # else the phone sees that it was cut short
                print(f"panel: file: {type(exc).__name__}", file=sys.stderr, flush=True)
                self._send(HTTPStatus.SERVICE_UNAVAILABLE, "現在連不到 OpenClaw。".encode())

    def _follow(self) -> None:
        """Server-sent events until the phone leaves or the Gateway does."""
        asked = parse_qs(urlsplit(self.path).query)
        wanted, with_cards = asked.get("shown", [""])[0], asked.get("cards") == ["1"]
        shown = int(wanted) if wanted.isascii() and wanted.isdigit() and len(wanted) < 5 else 0
        self._stream(chat.follow(self.server.cfg, shown or chat.SHOWN, with_cards))

    def _follow_private(self, body: object) -> None:
        """A POST, because the pass must not stand in an address."""
        shown = body.get("shown") if isinstance(body, dict) else None
        shown = shown if type(shown) is int else chat.SHOWN
        self._stream(self.server.room.follow(body, shown))

    def _stream(self, items: Iterator[tuple[str, dict] | None]) -> None:
        self.close_connection = True
        self.server.hold(self.connection)
        try:
            self._head(HTTPStatus.OK, "text/event-stream; charset=utf-8", "no-store")
            try:
                for item in items:
                    if item is None:
                        self._event("beat", {})  # the page can tell a dead line from a quiet one
                    else:
                        self._event(*item)
            except GatewayError as exc:
                print(f"panel: chat: {exc}", file=sys.stderr, flush=True)
                self._event("away", {})
            except chat.ChatError:
                self._event("locked", {})  # a private visit that is over
        except OSError:
            pass  # the phone left
        finally:
            self.server.let_go(self.connection)

    def _event(self, name: str, data: dict) -> None:
        body = json.dumps(data, ensure_ascii=False).encode(errors="replace")
        whole = b"event: %s\ndata: %s\n\n" % (name.encode(), body)
        for at in range(0, len(whole), PIECE):  # ``timeout`` counts for each piece
            self.wfile.write(whole[at : at + PIECE])

    def _send(
        self,
        status: HTTPStatus,
        body: bytes,
        kind: str = "text/plain; charset=utf-8",
        cache: str = "no-store",
    ) -> None:
        self._head(status, kind, cache, ("Content-Length", str(len(body))))
        self.wfile.write(body)

    def _head(self, status: HTTPStatus, kind: str, cache: str, *more: tuple[str, str]) -> None:
        self.send_response(status)
        for name, value in (
            ("Content-Type", kind),
            *more,
            ("Cache-Control", cache),
            ("Content-Security-Policy", CSP),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Cross-Origin-Resource-Policy", "same-origin"),
        ):
            self.send_header(name, value)
        self.end_headers()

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
        self.room = private.Room(cfg)
        self._lock = threading.Lock()
        self._kept = (float("-inf"), b"")
        self._open: list[socket.socket] = []  # chats being followed, oldest first

    def handle_error(self, request: object, client_address: object) -> None:
        """One line, no traceback: usually a phone that went to sleep mid-answer."""
        print(f"panel: {type(sys.exc_info()[1]).__name__}", file=sys.stderr, flush=True)

    def hold(self, conn: socket.socket) -> None:
        with self._lock:
            self._open.append(conn)
            old = self._open[:-MAX_OPEN]
            del self._open[: len(old)]
        for c in old:
            with suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)  # its thread stops at the next write

    def let_go(self, conn: socket.socket) -> None:
        with self._lock:
            if conn in self._open:
                self._open.remove(conn)

    def pin(self, cfg: SecretaryConfig, body: object) -> dict:
        return self._change(pins.change, cfg, body)

    def task(self, cfg: SecretaryConfig, body: object) -> dict:
        return self._change(tasks.change, cfg, body)

    def _change(self, change: Callable, cfg: SecretaryConfig, body: object) -> dict:
        try:
            return change(cfg, body, self.clock())
        except (
            OSError,
            ValueError,
            TypeError,
            AttributeError,
        ) as exc:  # the list cannot be read or written
            print(f"panel: tasks: {type(exc).__name__}", file=sys.stderr, flush=True)
            raise chat.ChatError("broken") from None
        finally:
            with self._lock:
                self._kept = (float("-inf"), b"")  # the next look shows it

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
