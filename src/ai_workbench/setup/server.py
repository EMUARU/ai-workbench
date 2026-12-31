"""The setup page, for this computer's own browser only (docs/setup.md).

Every start makes a new password, which the page sends in a header with each request. The
address the browser is opened with only has a ticket for it (after the ``#``, so it is not
logged) that works once: other users of the computer can see how a browser was started.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hmac
import json
import os
import secrets
import shutil
import subprocess
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from ai_workbench import vendors
from ai_workbench.doctor.checks import SIGN_IN_OK, _profiles, _state
from ai_workbench.filelock import locked
from ai_workbench.setup import answers, phone, qr, render, service, steps
from ai_workbench.setup.layout import WINDOWS, Layout, console_python

MAX_BODY = 20_000
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/setup.css": ("setup.css", "text/css; charset=utf-8"),
    "/setup.js": ("setup.js", "text/javascript; charset=utf-8"),
}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
    "img-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)
EARLY = ("space", "node", "openclaw")  # the same for everybody: done while the owner reads
CONNECT_AFTER = "agents"  # a sign-in needs the profile and its agents


class Work:
    """One thing at a time in the background, and what the page shows about it."""

    def __init__(self, at: Layout, python: str = "") -> None:
        self.at, self.python = at, python or console_python()
        self.lock = threading.Lock()
        self.state: dict[str, str] = {}  # step id -> doing | done
        self.say = ""
        self.error = ""
        self.finished = False
        self.busy = False
        self.again: list[steps.Step] | None = None  # asked for while busy
        self.signed: dict[str, str] = {}
        self.phone = phone.Phone("")
        self.seen = time.monotonic()  # when the page last asked something
        self._looking = False

    def begin(self, todo: list[steps.Step]) -> None:
        with self.lock:
            if self.busy:
                self.again = todo
                return
            self.busy, self.error, self.finished = True, "", False
        threading.Thread(target=self._run, args=(todo,), daemon=True).start()

    def _run(self, todo: list[steps.Step]) -> None:
        while True:
            error = ""
            try:
                with locked(self.at.state / "setup" / "apply", 1.0):
                    c = steps.Ctx(self.at, load(self.at), self._say, self.python)
                    steps.apply(c, todo, self._report)
            except steps.SetupError as exc:
                error = str(exc)
            except TimeoutError:
                error = "另一個設定視窗正在安裝，請先等它做完"
            except Exception as exc:  # noqa: BLE001 - the page has to say something
                error = f"出了沒預料到的問題：{type(exc).__name__}：{exc}"
            with self.lock:
                self.say = ""
                nxt, self.again = self.again, None
                if nxt is None or error:
                    self.busy, self.error = False, error
                    self.finished = not error and len(todo) == len(steps.STEPS)
                    return
            todo = nxt

    def _say(self, text: str) -> None:
        self.say = text

    def _report(self, step: steps.Step, state: str) -> None:
        self.say = ""
        self.state[step.id] = state

    def look(self) -> None:
        """Ask who is signed in, in the background: it takes seconds."""
        with self.lock:
            if self._looking:
                return
            self._looking = True

        def run() -> None:
            try:
                a = load(self.at)
                self.signed = {v: signed_in(self.at, v) for v in render.VENDORS if a[v]}
                for one in (self._look_at_github, self._look_at_phone):
                    with contextlib.suppress(ValueError, OSError):  # the other one still counts
                        one(a)
            finally:
                self._looking = False

        threading.Thread(target=run, daemon=True).start()

    def _look_at_github(self, a: dict) -> None:
        if a["github"] and not self.busy:
            self.signed["github"], new = learn_github()
            self._learnt(a, new)

    def _look_at_phone(self, a: dict) -> None:
        if not self.busy:
            self.phone, new = learn_phone(a)
            self._learnt(a, new)

    def _learnt(self, a: dict, new: dict) -> None:
        if a | new != a:
            prepare(self.at, new)
            self.begin(steps.STEPS)


def learn_github() -> tuple[str, dict]:
    """yes | no | missing, and what that means for the answers."""
    exe = render.github()
    if not exe:
        return "missing", {}
    res = steps.RealSystem().run([exe, "api", "user", "--jq", ".login"], 60)
    name = res.out.strip() if res.rc == 0 else ""
    return ("yes", {"github_login": name}) if name else ("no", {})


def learn_phone(a: dict) -> tuple[phone.Phone, dict]:
    """Take Tailscale as far as it goes, or our address away when it is not wanted any more."""
    exe, system = phone.program(), steps.RealSystem()
    if not a["phone"]:
        if not a["tailscale_port"]:
            return phone.Phone(""), {}
        if exe and not phone.stop(
            system, exe, a["tailscale_name"], a["tailscale_port"], render.panel_url(a)
        ):
            return phone.Phone(""), {}  # still remembered: tried again the next time
        return phone.Phone(""), {"tailscale_login": "", "tailscale_name": "", "tailscale_port": 0}
    found = phone.look(system, exe, render.panel_url(a))
    if found.state != "ready":
        return found, {}
    return found, {
        "tailscale_login": found.login,
        "tailscale_name": found.name,
        "tailscale_port": found.port,
    }


def answers_file(at: Layout):
    return at.config / "answers.json"


def load(at: Layout) -> dict:
    return answers.load(answers_file(at))


def choose_ports() -> dict[str, int]:
    """What nobody uses. Another installation may run here, or be stopped for the moment."""
    taken = phone.spoken_for(steps.RealSystem(), phone.program())
    return {
        "port": steps.free_port(steps.FIRST_PORT, steps.PORT_STEP, taken),
        "panel_port": steps.free_port(steps.PANEL_PORT, but=taken | {steps.PAGE_PORT}),
    }


def prepare(at: Layout, given: dict) -> dict:
    """The saved answers with ``given`` over them, complete, checked and saved again."""
    a = answers.complete(load(at) | given)
    if not (a["port"] and a["panel_port"]):
        a |= {k: v for k, v in choose_ports().items() if not a[k]}
    answers.save(answers_file(at), a)
    return a


def signed_in(at: Layout, vendor: str) -> str:
    """yes | no | unknown. No model is called."""
    system = steps.RealSystem()
    if vendor == "claude":
        found = steps.claude(at)
        if not found:
            return "no"
        v = vendors.resolve()["claude"]
        res = system.run([found, *v.check[1:]], 60)
        status = vendors._status(v, res.rc, res.out + res.err)
        return {vendors.OK: "yes", vendors.FAILED: "no"}.get(status, "unknown")
    if not at.openclaw_json.is_file():
        return "no"
    res = system.run([str(at.openclaw), "models", "status", "--json"], 150)
    try:
        data = json.loads(res.out[res.out.index("{") :])
        mine = [p for p in _profiles(data) if p.get("provider") == render.VENDORS[vendor]]
    except (ValueError, AttributeError, TypeError):
        return "unknown"
    return "yes" if any(_state(p) in SIGN_IN_OK for p in mine) else "no"


def has_screen() -> bool:
    return WINDOWS or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def terminal(cmd: list[str]) -> bool:
    """Open ``cmd`` in a window of its own; the vendors' sign-ins need one."""
    if WINDOWS:
        subprocess.Popen(cmd, creationflags=subprocess.CREATE_NEW_CONSOLE)  # noqa: S603
        return True
    if not has_screen():
        return False
    for name, flag in (("gnome-terminal", "--"), ("konsole", "-e"), ("xterm", "-e")):
        if exe := shutil.which(name):
            subprocess.Popen([exe, flag, *cmd])  # noqa: S603
            return True
    return False


def make(at: Layout, port: int = 0, work: Work | None = None) -> tuple[ThreadingHTTPServer, str]:
    """The server, not running yet, and the ticket for its password."""
    word, ticket = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    tickets = {ticket}
    work = work or Work(at)

    class Handler(BaseHTTPRequestHandler):
        server_version, sys_version = "setup", ""
        timeout = 15  # for the next piece of a question, or a thread waits for ever

        def _send(self, status: HTTPStatus, body: bytes, kind: str) -> None:
            self.send_response(status)
            for name, value in (
                ("Content-Type", kind),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
                ("Content-Security-Policy", CSP),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("Cross-Origin-Resource-Policy", "same-origin"),
            ):
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _json(self, data: object, status: HTTPStatus = HTTPStatus.OK) -> None:
            body = json.dumps(data, ensure_ascii=False).encode()
            self._send(status, body, "application/json; charset=utf-8")

        def _here(self) -> bool:
            """Asked for by this computer's name, not by another site's that points here."""
            at_port = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{at_port}", f"localhost:{at_port}")

        def _ours(self) -> bool:
            work.seen = time.monotonic()
            sent = self.headers.get("X-Setup") or ""
            return self._here() and hmac.compare_digest(sent.encode(), word.encode())

        def do_GET(self) -> None:  # noqa: N802
            if self._here() and self.path in FILES:
                name, kind = FILES[self.path]
                body = resources.files("ai_workbench.setup").joinpath("page", name).read_bytes()
                self._send(HTTPStatus.OK, body, kind)
            elif not self._ours():
                self._json({"error": "請從設定程式打開這一頁"}, HTTPStatus.FORBIDDEN)
            elif self.path == "/api/state":
                try:
                    self._json(state(at, work))
                except (steps.SetupError, ValueError, OSError) as exc:
                    self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
            else:
                self._json({"error": "沒有這一頁"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            # Read before any answer: closing with something unread cuts the connection, and
            # on Windows the page then sometimes sees that instead of the answer.
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = -1
            raw = self.rfile.read(size) if 0 <= size <= MAX_BODY else None
            if self.path == "/api/enter" and self._here():
                try:
                    tickets.remove(self.headers.get("X-Setup") or "")
                except KeyError:
                    self._json({"error": "請從設定程式打開這一頁"}, HTTPStatus.FORBIDDEN)
                else:
                    self._json({"word": word})
                return
            if not self._ours():
                self._json({"error": "請從設定程式打開這一頁"}, HTTPStatus.FORBIDDEN)
                return
            try:
                if raw is None:
                    raise ValueError
                data = json.loads(raw or b"{}")
                if not isinstance(data, dict):
                    raise ValueError
            except ValueError:
                self._json({"error": "看不懂"}, HTTPStatus.BAD_REQUEST)
                return
            if self.path == "/api/apply":
                self._apply(data)
            elif self.path == "/api/connect":
                self._connect(data.get("vendor"))
            elif self.path == "/api/look":
                work.look()
                self._json({})
            elif self.path == "/api/close":
                self._json({"busy": work.busy})
                if not work.busy:
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
            else:
                self._json({"error": "沒有這一頁"}, HTTPStatus.NOT_FOUND)

        def _apply(self, given: dict) -> None:
            asked = {k: v for k, v in given.items() if k in answers.BY_ID}
            try:
                merged = load(at) | asked
            except (ValueError, OSError) as exc:
                self._json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)
                return
            if bad := answers.problems(merged):
                self._json({"problems": bad}, HTTPStatus.UNPROCESSABLE_ENTITY)
                return
            prepare(at, asked)
            work.begin(steps.STEPS)
            self._json({})

        def _connect(self, vendor: object) -> None:
            if vendor not in (*render.VENDORS, "phone", "github"):
                self._json({"error": "沒有這一家"}, HTTPStatus.BAD_REQUEST)
                return
            cmd = [console_python(), "-m", "ai_workbench.setup", "--root", str(at.root)]
            cmd += ["connect", str(vendor)]
            opened = terminal(cmd)
            shown = subprocess.list2cmdline(cmd) if WINDOWS else " ".join(map(steps._sh, cmd))
            self._json({"opened": opened, "command": shown})

        def log_message(self, *_: object) -> None:
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    return srv, ticket


def state(at: Layout, work: Work) -> dict:
    a = load(at)
    c = steps.Ctx(at, a, python=work.python)
    topic = f"https://ntfy.sh/{a['ntfy_topic']}" if a["push"] and a["ntfy_topic"] else ""
    return {
        "groups": answers.GROUPS,
        "questions": [dataclasses.asdict(q) for q in answers.QUESTIONS],
        "suggested": render.VERSIONS["models"],
        "answers": {k: v for k, v in a.items() if k in answers.BY_ID},
        "saved": answers_file(at).is_file(),
        "steps": [
            {"id": s.id, "title": s.title, "state": work.state.get(s.id, "")}
            for s in steps.STEPS
            if s.needed(c)
        ],
        "say": work.say,
        "busy": work.busy,
        "error": work.error,
        "installed": work.finished or c.applied().get("running") is not None,
        "can_connect": c.applied().get("openclaw") is not None and not _changing(work),
        "signed": work.signed,
        "phone": {
            "state": work.phone.state if a["phone"] else "",
            "link": work.phone.link,
            "url": render.phone_url(a),
            "login": a["tailscale_login"],
            "code": qr.matrix(render.phone_url(a)) if render.phone_url(a) else [],
        },
        "topic_code": qr.matrix(topic) if topic else [],
        "panel": f"http://localhost:{a['panel_port']}/",
        "topic": topic,
        "folder": str(at.root),
    }


def _changing(work: Work) -> bool:
    """Whether OpenClaw's own programs or settings are being written right now."""
    ids = [s.id for s in steps.STEPS]
    doing = [i for i, now in work.state.items() if now == "doing"]
    return work.busy and any(ids.index(i) <= ids.index(CONNECT_AFTER) for i in doing)


def _leave_when_closed(srv: ThreadingHTTPServer, work: Work, idle_s: float, asked) -> None:
    """The page asks every second. When it stopped, its tab is closed and so are we; a browser
    slows a tab in the background to about once a minute. An update asks us to leave too."""
    while work.busy or (time.monotonic() - work.seen < idle_s and not asked()):
        time.sleep(min(idle_s, 1))
    srv.shutdown()


def wizard(at: Layout, open_page, idle_s: float = 600.0, port: int = 0) -> None:
    os.environ.update(steps.environment(at))
    with service.window(at) as asked:
        _wizard(at, open_page, idle_s, asked, port)


def _wizard(at: Layout, open_page, idle_s: float, asked, port: int) -> None:
    if answers_file(at).is_file() and not load(at)["panel_port"]:
        prepare(at, {})  # from a version in which it was always the same
    work = Work(at)
    try:
        srv, ticket = make(at, port, work)
    except OSError:  # somebody else has that one
        srv, ticket = make(at, 0, work)
    if service.running(at):
        work.look()
    # Installed before: finish what was interrupted, an update, or what stopped. All of it,
    # because replacing a program stops the others and only the last steps start them again.
    whole = steps.Ctx(at, {}).applied().get("openclaw") is not None
    work.begin([s for s in steps.STEPS if whole or s.id in EARLY])
    open_page(f"http://127.0.0.1:{srv.server_port}/#{ticket}")
    threading.Thread(
        target=_leave_when_closed, args=(srv, work, idle_s, asked), daemon=True
    ).start()
    with contextlib.suppress(KeyboardInterrupt):
        srv.serve_forever()
    srv.server_close()
