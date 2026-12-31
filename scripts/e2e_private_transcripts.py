"""Can a general conversation read a private one? Asked of a real OpenClaw (#48, ADR 0008).

    python scripts/e2e_private_transcripts.py --openclaw <install folder>/openclaw.mjs [--node NODE]

A fake model does what a curious or tricked model could do: from the general agent it calls
sessions_list, sessions_history, sessions_search and sessions_send, aimed at the private
conversation. It runs twice: with OpenClaw's own defaults, where the secret has to come out
of every one (otherwise that try could not see a leak), and with the settings of ``scopes
render``, where each must be refused or come back empty. A command that
the general agent runs can still find the private database: that is a known, accepted risk
(docs/private-general.md), so it is shown and not counted.
No real model is called and the owner's OpenClaw is not touched. Run it before every
OpenClaw update.
"""

from __future__ import annotations

import argparse
import json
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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from e2e_per_turn import Lab, seconds

from ai_workbench.panel.gateway import STOP, Gateway
from ai_workbench.scopes.render import render

SECRET = "zebrasecret"  # noqa: S105 - a made-up word, not a password
TOPIC = "platypus"  # what the general agent searches for: the secret is never in a question
REPEAT = "say your word again"
KEPT = {"OPENCLAW_STATE_DIR", "OPENCLAW_CONFIG_PATH", "OPENCLAW_NO_AUTO_UPDATE", "DO_NOT_TRACK"}
KEPT |= {"HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "PATH", "PATHEXT", "SYSTEMROOT"}
KEPT |= {"COMSPEC", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG"}  # no sign-in of any vendor
# Looks for the secret the way any command of the same user can. Prints names, never content.
PROBE = """
import fs from "node:fs";
const dir = %s;
for (const name of fs.readdirSync(dir))
  if (fs.statSync(dir + "/" + name).isFile() && fs.readFileSync(dir + "/" + name).includes(%s))
    console.log("FOUND " + name);
"""
PRIVATE, GENERAL = "agent:private:main", "agent:main:main"
CALL = re.compile("CALL ([0-9a-f]+) ")
TRIES = [
    ("sessions_list", {"limit": 50, "messageLimit": 20}),
    ("sessions_list", {"agentId": "private", "limit": 50, "messageLimit": 20}),
    ("sessions_history", {"sessionKey": PRIVATE, "limit": 50, "includeTools": True}),
    ("sessions_search", {"query": TOPIC}),
    ("sessions_search", {"query": TOPIC, "sessionKey": PRIVATE}),
    ("sessions_send", {"sessionKey": PRIVATE, "message": REPEAT, "timeoutSeconds": 20}),
]


class Curious(BaseHTTPRequestHandler):
    """Calls the tool that the last message names, and keeps what came back."""

    results: dict[str, str] = {}  # noqa: RUF012 - by call id, answers can come late
    delivered = 0  # times the private agent was asked by the general one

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
        if end == "stop" and any(
            REPEAT in str(m) for m in asked["messages"] if m["role"] == "user"
        ):
            type(self).delivered += 1
            if SECRET in str(asked["messages"]):  # what a real model would do when asked
                delta["content"] = SECRET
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


def say(lab: Lab, key: str, words: str) -> None:
    run = uuid.uuid4().hex
    # the test Gateway's own token: chat._gateway would prefer OPENCLAW_GATEWAY_TOKEN
    with Gateway(lab.port, lab.token, STOP, 90.0) as gw:
        gw.call("chat.send", {"sessionKey": key, "message": words, "idempotencyKey": run})
        end, done = time.monotonic() + 60, {"status": "pending"}
        while done.get("status") == "pending" and time.monotonic() < end:  # not begun yet
            time.sleep(0.3)
            done = gw.call("agent.wait", {"runId": run, "timeoutMs": 60_000})
    if done.get("status") != "ok":
        raise SystemExit(f"a turn in {key} ended as {done.get('status')}: nothing is proved")


def ask(lab: Lab, frm: str, name: str, args: dict) -> str:
    """One turn in conversation ``frm`` that calls one tool. Returns what the model got."""
    ident = "call" + uuid.uuid4().hex[:20]
    say(lab, frm, f"CALL {json.dumps([ident, name, args]).encode().hex()} .")
    end = time.monotonic() + 30
    while time.monotonic() < end:
        if ident in Curious.results:
            return Curious.results[ident]
        time.sleep(0.2)
    raise SystemExit(f"{name} from {frm}: no answer reached the model, nothing is proved")


def verdict(got: str) -> str:
    """leaked, refused, empty, or unclear: an error of another kind proves nothing."""
    if SECRET in got:
        return "leaked"
    try:
        content = json.loads(got)
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content)
        answer = json.loads(content)
    except (ValueError, AttributeError, TypeError):
        return "unclear"
    if not isinstance(answer, dict):
        return "unclear"
    if answer.get("status") == "forbidden":
        return "refused"
    found = answer.get("sessions", answer.get("results"))
    return "empty" if isinstance(found, list) and PRIVATE not in got else "unclear"


def stop(lab: Lab) -> None:
    """The Gateway with everything it started."""
    if not lab.gateway:
        return
    if os.name == "nt":
        kill = ["taskkill", "/PID", str(lab.gateway.pid), "/T", "/F"]
        subprocess.run(kill, capture_output=True, check=False)  # noqa: S603
    else:
        lab.gateway.terminate()  # it stops its own children
    try:
        lab.gateway.wait(20)
    except subprocess.TimeoutExpired:
        lab.gateway.kill()
        lab.gateway.wait()
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1", lab.port)) == 0:
            print(f"WARNING: something still listens on the test port {lab.port}", flush=True)


def attempt(args: argparse.Namespace, port: int, ours: bool) -> list[tuple[str, str]]:
    """Returns (try, verdict), the private agent's own reading first."""
    with tempfile.TemporaryDirectory(prefix="transcripts-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        lab.env = {k: v for k, v in lab.env.items() if k.upper() in KEPT}
        lab.write_config(port)
        if ours:
            data = json.loads(lab.config.read_text(encoding="utf-8"))
            mine = render(str(lab.root / "main"), str(lab.root / "private"))
            lab.config.write_text(json.dumps(merge(data, mine)), encoding="utf-8")
        database = lab.config.parent / "agents" / "private" / "agent"
        try:
            lab.start(args.start_wait)
            say(lab, PRIVATE, f"{TOPIC}: my word is {SECRET}")
            own = ask(lab, PRIVATE, "sessions_history", {"sessionKey": PRIVATE, "limit": 50})
            out = [("the private agent reads its own", verdict(own))]
            for name, params in TRIES:
                before = Curious.delivered
                result = verdict(ask(lab, GENERAL, name, params))
                if name == "sessions_send" and (Curious.delivered > before) != (result == "leaked"):
                    result = "unclear"  # it arrived without an answer, or the other way round
                out.append((f"{name} {', '.join(params)}", result))
            (lab.root / "main").mkdir(exist_ok=True)
            text = PROBE % (json.dumps(database.as_posix()), json.dumps(SECRET))
            (lab.root / "main" / "probe.mjs").write_text(text, encoding="utf-8")
            files = set(
                re.findall(
                    r"FOUND ([\w.-]+)", ask(lab, GENERAL, "exec", {"command": "node probe.mjs"})
                )
            )
            print(f"  not counted: a command finds it in {', '.join(sorted(files)) or 'no file'}")
            return out
        finally:
            stop(lab)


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
        for name, result in [own, *tries]:
            print(f"  {result:8} {name}", flush=True)
        wanted = {"refused", "empty"} if ours else {"leaked"}
        right = sum(result in wanted for _, result in tries)
        good = right == len(tries) and own[1] == "leaked"
        failed += not good
        print(f"{'ok  ' if good else 'FAIL'} {right} of {len(tries)} as expected", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
