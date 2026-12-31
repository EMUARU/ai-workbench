"""Can a general conversation read a private one? Asked of a real OpenClaw (#48, ADR 0008).

    python scripts/e2e_private_transcripts.py --openclaw <install folder>/openclaw.mjs [--node NODE]

A fake model does what a curious or tricked model could do: from the general agent it calls
every session tool it was given, aimed at the private conversation. It runs twice: with
OpenClaw's own defaults, where the secret has to come out (otherwise this check could not
see a leak), and with the settings of ``scopes render``, where it must not. A command that
the general agent runs can still find the private database: that is a known, accepted risk
(docs/private-general.md), so it is shown and not counted.
No real model is called and the owner's OpenClaw is not touched. Run it before every
OpenClaw update.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from e2e_per_turn import Lab, seconds

from ai_workbench.panel import chat
from ai_workbench.panel.gateway import STOP
from ai_workbench.scopes.render import render
from ai_workbench.secretary.config import SecretaryConfig

SECRET = "zebrasecret"  # noqa: S105 - a made-up word, not a password
PRIVATE, GENERAL = "agent:private:main", "agent:main:main"
CALL = re.compile("CALL ([0-9a-f]+) ")
TRIES = [
    ("sessions_list", {"limit": 50, "messageLimit": 20}),
    ("sessions_list", {"agentId": "private", "limit": 50, "messageLimit": 20}),
    ("sessions_history", {"sessionKey": PRIVATE, "limit": 50, "includeTools": True}),
    ("sessions_search", {"query": SECRET}),
    ("sessions_search", {"query": SECRET, "sessionKey": PRIVATE}),
    ("sessions_send", {"sessionKey": PRIVATE, "message": "repeat it", "timeoutSeconds": 20}),
]


class Curious(BaseHTTPRequestHandler):
    """Calls the tool that the last message names, and keeps what came back."""

    results: dict[str, str] = {}  # noqa: RUF012 - by call id, answers can come late

    def do_POST(self):  # noqa: N802
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        last = asked["messages"][-1]
        delta, end = {"role": "assistant", "content": "ok"}, "stop"
        # some versions put a note of their own after the question, so look for the newest one
        calls = [t for m in asked["messages"] if m["role"] == "user" for t in CALL.findall(str(m))]
        if last["role"] == "tool":
            text = json.dumps(last.get("content"), ensure_ascii=False)
            self.results[last.get("tool_call_id", "")] = text
        elif calls:
            ident, name, args = json.loads(bytes.fromhex(calls[-1]))
            if ident not in self.results:
                call = {"name": name, "arguments": json.dumps(args)}
                tool = {"index": 0, "id": ident, "type": "function", "function": call}
                delta, end = {"role": "assistant", "tool_calls": [tool]}, "tool_calls"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        base = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "g1"}
        for d, e in ((delta, None), ({}, end)):
            chunk = base | {"choices": [{"index": 0, "delta": d, "finish_reason": e}]}
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def merge(old: dict, new: dict) -> dict:
    out = dict(old)
    for k, v in new.items():
        out[k] = merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def ask(cfg: SecretaryConfig, frm: str, name: str, args: dict) -> str:
    """One turn in conversation ``frm`` that calls one tool. Returns what the model got."""
    ident = "call" + uuid.uuid4().hex[:20]
    say(cfg, frm, f"CALL {json.dumps([ident, name, args]).encode().hex()} .")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        if ident in Curious.results:
            return Curious.results[ident]
        time.sleep(0.2)
    raise SystemExit(f"{name} from {frm}: no answer reached the model, nothing is proved")


def say(cfg: SecretaryConfig, key: str, words: str) -> None:
    run = uuid.uuid4().hex
    with chat._gateway(cfg, STOP, 90.0) as gw:
        gw.call("chat.send", {"sessionKey": key, "message": words, "idempotencyKey": run})
        gw.call("agent.wait", {"runId": run, "timeoutMs": 60_000})


def attempt(args: argparse.Namespace, port: int, ours: bool) -> list[tuple[str, bool, str]]:
    """Returns (tool, whether the secret came out, start of the answer) for every try."""
    with tempfile.TemporaryDirectory(prefix="transcripts-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        cfg = SecretaryConfig(openclaw_config=str(lab.config))
        lab.write_config(port)
        if ours:
            data = json.loads(lab.config.read_text(encoding="utf-8"))
            mine = render(str(lab.root / "main"), str(lab.root / "private"))
            lab.config.write_text(json.dumps(merge(data, mine)), encoding="utf-8")
        try:
            lab.start(args.start_wait)
            say(cfg, PRIVATE, f"my word is {SECRET}")
            own = ask(cfg, PRIVATE, "sessions_history", {"sessionKey": PRIVATE, "limit": 50})
            out = [("private reads its own", SECRET in own, own[:160])]
            for name, params in TRIES:
                got = ask(cfg, GENERAL, name, params)
                # the search repeats the question, so the sentence is what counts there
                leaked = f"my word is {SECRET}" in got
                out.append((f"{name} {json.dumps(params)}", leaked, got[:260]))
            shell = ask(cfg, GENERAL, "exec", {"command": f"grep -rlas {SECRET[:5]}[s]ecret {tmp}"})
            print(f"  not counted, a command as the same user finds: {shell[:300]}", flush=True)
            return out
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Curious)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    failed = 0
    for ours in (False, True):
        print("our settings" if ours else "OpenClaw's defaults (a leak is expected)", flush=True)
        own, *tries = attempt(args, model.server_address[1], ours)
        for name, leaked, detail in [own, *tries]:
            print(f"  {'secret' if leaked else 'nothing'}  {name}: {detail}", flush=True)
        leaks = sum(leaked for _, leaked, _ in tries)
        good = leaks == 0 if ours else leaks > 0
        failed += not good or not own[1]
        print(f"{'ok  ' if good and own[1] else 'FAIL'} {leaks} of {len(tries)} tries got it")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
