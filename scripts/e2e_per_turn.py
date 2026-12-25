"""End-to-end check of the per-turn router on a real OpenClaw install (#88).

    python scripts/e2e_per_turn.py --openclaw path/to/node_modules/openclaw/openclaw.mjs

Starts a second Gateway on a free port with its own temporary state folder, installs
``plugins/per-turn-router`` into it, and points it at two fake model servers on this
machine. It never reads the real OpenClaw settings, signs in, or calls a real model.
Exit code 0: every check passed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from ai_workbench.router import hints

PLUGIN = Path(__file__).parents[1] / "plugins" / "per-turn-router"
ROUTER = """
[per_turn]
enabled = true
[per_turn.models]
chatgpt = "fakegpt/g1"
claude = "fakeclaude/c1"
[per_turn.providers]
chatgpt = "fakegpt"
claude = "fakeclaude"
[per_turn.agents]
main = "chat"
"""


class Vendors(BaseHTTPRequestHandler):
    """Both fake vendors; the first path segment says which. ``status`` makes one fail."""

    calls: list[str] = []
    status: dict[str, int] = {}

    def do_POST(self):  # noqa: N802
        vendor = self.path.split("/")[1]
        self.rfile.read(int(self.headers.get("content-length", 0)))
        self.calls.append(vendor)
        status = self.status.get(vendor, 200)
        self.send_response(status)
        self.send_header("content-type", "text/event-stream" if status == 200 else "text/json")
        self.end_headers()
        if status != 200:
            self.wfile.write(b'{"error":{"message":"fake failure"}}')
            return
        for delta, end in (
            ({"role": "assistant", "content": f"from-{vendor}"}, None),
            ({}, "stop"),
        ):
            choice = {"index": 0, "delta": delta, "finish_reason": end}
            chunk = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m"}
            self.wfile.write(f"data: {json.dumps(chunk | {'choices': [choice]})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def seconds(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError(f"{text} is not a number of seconds above 0")
    return value


class Lab:
    def __init__(self, node: str, openclaw: str, root: Path):
        self.root, self.base = root, [node, openclaw]
        self.port, self.token = free_port(), uuid.uuid4().hex
        self.hints = root / "route-hints.json"
        self.config = root / "state" / "openclaw.json"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCLAW_")} | {
            "OPENCLAW_STATE_DIR": str(root / "state"),
            "OPENCLAW_CONFIG_PATH": str(self.config),
            # The real sign-ins, caches and locks are out of reach.
            **{k: str(root / "home") for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")},
            "DO_NOT_TRACK": "1",
            "OPENCLAW_NO_AUTO_UPDATE": "1",
            "PATH": str(Path(node).parent) + os.pathsep + os.environ["PATH"],
        }
        (root / "home").mkdir()
        self.gateway = None

    def cli(self, *args: str, timeout: int = 150) -> str:
        r = subprocess.run(  # noqa: S603
            [*self.base, *args],
            env=self.env, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
        )  # fmt: skip
        if r.returncode:
            raise RuntimeError(f"openclaw {args[0]} {args[1]}: {(r.stdout + r.stderr)[-1500:]}")
        return r.stdout

    def write_config(self, vendors: int) -> None:
        def vendor(name: str, model: str) -> dict:
            m = {"id": model, "name": model, "contextWindow": 200000, "maxTokens": 4096}
            m["input"] = ["text", "image"]  # otherwise OpenClaw drops photos without a word
            url = f"http://127.0.0.1:{vendors}/{name}/v1"
            return {"baseUrl": url, "api": "openai-completions", "apiKey": "fake", "models": [m]}

        self.config.parent.mkdir(parents=True)
        workspaces = {a: {"workspace": str(self.root / a)} for a in ("main", "private")}
        data = {
            "gateway": {
                "mode": "local", "port": self.port, "bind": "loopback",
                "auth": {"mode": "token", "token": self.token},
            },
            "agents": {
                "defaults": {"model": {"primary": "fakegpt/g1"}, "skipBootstrap": True,
                             "systemAgent": {"agentId": "main"}},
                "ownership": "explicit",
                "entries": workspaces,
            },
            "models": {"mode": "merge", "providers": {
                "fakegpt": vendor("fakegpt", "g1"), "fakeclaude": vendor("fakeclaude", "c1")}},
        }  # fmt: skip
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def install(self) -> None:
        self.cli("plugins", "install", str(PLUGIN), "--force", "--accept-capabilities")
        data = json.loads(self.config.read_text(encoding="utf-8"))
        entry = data["plugins"]["entries"].setdefault("per-turn-router", {})
        entry["enabled"] = True
        entry["config"] = {
            "hintsFile": str(self.hints),
            "allowedProviders": ["fakegpt", "fakeclaude"],
        }
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def start(self, wait_s: float) -> None:
        log = self.root / "gateway.log"
        with log.open("w") as fh:
            self.gateway = subprocess.Popen(  # noqa: S603
                [*self.base, "gateway", "run"], env=self.env, stdout=fh, stderr=subprocess.STDOUT
            )
        end, text = time.monotonic() + wait_s, ""
        while time.monotonic() < end:
            time.sleep(min(1, wait_s))
            stopped = self.gateway.poll() is not None  # before reading: nothing is missed
            text = re.sub(r"\x1b\[\d+m", "", log.read_text(encoding="utf-8", errors="replace"))
            if stopped:
                raise RuntimeError("the test Gateway stopped: " + text[-1500:])
            if re.search(r"\[gateway\] ready", text) and self.gateway.poll() is None:
                return
        raise RuntimeError(f"the test Gateway was not ready in {wait_s:g} s: " + text[-1500:])

    def quota(self, chatgpt: float, claude: float, age_min: float = 0) -> None:
        """Writes a ledger and lets the real router turn it into hints."""
        now = datetime.now(UTC) - timedelta(minutes=age_min)
        rows = [
            f"{now.isoformat()},{name},weekly,daily,{used},{(now + timedelta(days=3)).isoformat()},"
            for name, used in (("chatgpt", chatgpt), ("claude", claude))
        ]
        ledger, router = self.root / "quota.csv", self.root / "router.toml"
        head = "date,provider,window,purpose,used_pct,reset_at,note"
        ledger.write_text("\n".join([head, *rows, ""]), encoding="utf-8")
        router.write_text(ROUTER, encoding="utf-8")
        hints.refresh(ledger, router, self.hints, now)

    def send(self, session: str, message: str) -> tuple[list[str], float]:
        """One turn the way the web chat sends it. Returns (vendors called, seconds)."""
        before, start = len(Vendors.calls), time.monotonic()
        run = uuid.uuid4().hex
        params = {"sessionKey": session, "message": message, "idempotencyKey": run}
        self.rpc("chat.send", params)
        done = json.loads(self.rpc("agent.wait", {"runId": run, "timeoutMs": 140_000}))
        if done.get("status") != "ok":
            raise RuntimeError(f"the turn did not finish: {done}")
        return Vendors.calls[before:], time.monotonic() - start

    def last_reply(self, session: str) -> str:
        """Which vendor answered the last message, as the chat history shows it."""
        history = json.loads(self.rpc("chat.history", {"sessionKey": session, "limit": 10}))
        answer = "nobody"
        for message in history["messages"]:
            if message.get("role") == "user":
                answer = "nobody"  # only what comes after the last message counts
            elif (
                message.get("role") == "assistant" and message.get("model") != "delivery-mirror"
            ):  # OpenClaw's own notices
                found = re.search(r"from-(\w+)", json.dumps(message.get("content")))
                answer = found.group(1) if found else answer
        return answer

    def rpc(self, method: str, params: dict) -> str:
        return self.cli(
            "gateway", "call", method, "--token", self.token, "--timeout", "145000",
            "--json", "--params", json.dumps(params),
        )  # fmt: skip


def checks(lab: Lab):
    """Yields (what must hold, whether it did, detail)."""

    def turn(name, session, want, message="hi"):
        calls, seconds = lab.send(session, message)
        reply = lab.last_reply(session)
        ok = calls == want and reply == want[-1]
        return name, ok, f"{calls}, answer from {reply}, {seconds:.1f}s"

    yield turn("no hints file: normal model", "agent:main:a", ["fakegpt"])
    lab.quota(chatgpt=60, claude=10)
    yield turn("ChatGPT past its line: Claude", "agent:main:a", ["fakeclaude"])
    yield turn("agent that is not listed: normal model", "agent:private:a", ["fakegpt"])
    lab.quota(chatgpt=10, claude=10)
    yield turn("ChatGPT has room: ChatGPT, same conversation", "agent:main:a", ["fakegpt"])
    lab.quota(chatgpt=60, claude=10, age_min=61)
    yield turn("reading older than an hour: normal model", "agent:main:a", ["fakegpt"])
    lab.quota(chatgpt=60, claude=10)
    lab.send("agent:main:b", "/model fakegpt/g1 -s")
    yield turn("owner picked a model: kept", "agent:main:b", ["fakegpt"])
    yield turn("another conversation still routed", "agent:main:c", ["fakeclaude"])
    Vendors.status["fakeclaude"] = 500
    calls, seconds = lab.send("agent:main:d", "hi")
    reply = lab.last_reply("agent:main:d")
    ok = calls[:1] == ["fakeclaude"] and calls[-1:] == ["fakegpt"] and reply == "fakegpt"
    detail = f"{len(calls)} calls, answer from {reply}, {seconds:.1f}s"
    yield "Claude down: the turn is answered by the normal model", ok, detail
    yield turn("next turn goes straight to the normal model", "agent:main:d", ["fakegpt"])


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node.exe that OpenClaw needs")
    p.add_argument(
        "--start-wait", type=seconds, default=300, metavar="S",
        help="seconds to wait for the test Gateway (a busy Windows laptop took 117)",
    )  # fmt: skip
    args = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Vendors)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="per-turn-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        try:
            lab.write_config(server.server_address[1])
            lab.install()
            lab.start(args.start_wait)
            for name, ok, detail in checks(lab):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
