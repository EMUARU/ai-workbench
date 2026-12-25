"""End-to-end check of the facts plugin on a real OpenClaw install (docs/facts.md).

    python scripts/e2e_facts.py --openclaw path/to/node_modules/openclaw/openclaw.mjs

Starts its own Gateway with a temporary state folder (like ``e2e_per_turn.py``) and a fake
model that says what it is told to. No real settings, sign-ins or models are used.
Exit code 0: every check passed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from e2e_per_turn import Lab, seconds

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugins" / "facts"
FACTS = json.loads((ROOT / "evals" / "facts" / "facts.json").read_text(encoding="utf-8"))
QUESTIONS = json.loads((ROOT / "evals" / "facts" / "questions.json").read_text(encoding="utf-8"))


class Model(BaseHTTPRequestHandler):
    asked: list[dict] = []
    calls: list[dict] = []  # tool calls to make before the next answer

    def do_POST(self):  # noqa: N802
        self.asked.append(json.loads(self.rfile.read(int(self.headers.get("content-length", 0)))))
        delta, end = {"role": "assistant", "content": "好的。"}, "stop"
        if self.calls:
            args = json.dumps({"id": "facts", "args": self.calls.pop(0)}, ensure_ascii=False)
            call = {"name": "dispatch_action", "arguments": args}
            tool = {"index": 0, "id": f"c{len(self.asked)}", "type": "function", "function": call}
            delta, end = {"role": "assistant", "tool_calls": [tool]}, "tool_calls"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        for part, reason in ((delta, None), ({}, end)):
            choice = {"index": 0, "delta": part, "finish_reason": reason}
            base = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "m"}
            self.wfile.write(f"data: {json.dumps(base | {'choices': [choice]})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")

    def log_message(self, *args):
        pass


def content(message: dict) -> str:
    text = message.get("content") or ""
    return text if isinstance(text, str) else "\n".join(p.get("text", "") for p in text)


class FactsLab(Lab):
    def install(self) -> None:
        self.cli("plugins", "install", str(PLUGIN), "--force", "--accept-capabilities")
        data = json.loads(self.config.read_text(encoding="utf-8"))
        entry = data["plugins"]["entries"].setdefault("facts", {})
        entry["enabled"] = True
        own = {"file": str(self.facts("private")), "alsoRead": [str(self.facts("main"))]}
        entry["config"] = {
            "agents": {
                "main": {"file": str(self.facts("main"))},
                "private": own | {"private": True},
            }
        }
        plain = {"workspace": str(self.root / "plain")}  # OpenClaw's own way: all in MEMORY.md
        data["agents"]["entries"]["plain"] = plain
        self.config.write_text(json.dumps(data), encoding="utf-8")

    def facts(self, agent: str) -> Path:
        return self.root / agent / "facts" / "facts.md"

    def turn(self, session: str, message: str, *calls: dict) -> tuple[str, str, int]:
        """Returns (what the model got with the message, last tool answer, request size)."""
        Model.calls[:] = calls
        before = len(Model.asked)
        self.send(session, message)
        first, last = Model.asked[before], Model.asked[-1]
        with_it = next(
            content(m)
            for m in reversed(first["messages"])
            if m["role"] == "user" and message in content(m)
        )
        tools = [content(m) for m in last["messages"] if m["role"] == "tool"]
        size = sum(len(content(m)) for m in first["messages"])
        return with_it, tools[-1] if tools else "", size


def checks(lab: FactsLab):
    """Yields (what must hold, whether it did, detail)."""
    router = {"action": "save", "name": "路由器", "text": "ASUS AX86U", "also": ["wifi"]}
    said = {"said": "路由器是 AX86U"}
    _, answer, _ = lab.turn("agent:main:a", "幫我看這個網頁", router | said)
    ok = "Not done" in answer and not lab.facts("main").exists()
    yield "words the owner did not say save nothing", ok, answer[:60]
    _, answer, _ = lab.turn("agent:main:a", "對了，路由器是 AX86U", router | said)
    yield "the owner's words save it", answer == "Saved.", answer[:60]
    got, _, _ = lab.turn("agent:main:b", "wifi 好慢")
    yield "another conversation gets it", "路由器：ASUS AX86U" in got, got[-120:]
    got, _, _ = lab.turn("agent:main:b", "wifi 還是慢")
    yield "but only once", "AX86U" not in got, got[-60:]
    new = {"action": "save", "name": "路由器", "text": "ASUS BE92U", "said": "換成 BE92U"}
    _, answer, _ = lab.turn("agent:main:a", "路由器換成 BE92U 了", new)
    yield "a new value replaces the old one", "Before: ASUS AX86U" in answer, answer[:60]
    got, _, _ = lab.turn("agent:main:b", "wifi 好了")
    ok = "BE92U" in got and "AX86U" not in got
    yield "the other conversation gets the new value", ok, got[-120:]

    lab.rpc("sessions.reset", {"key": "agent:main:b"})
    got, _, _ = lab.turn("agent:main:b", "早")
    yield "a conversation that was reset gets it again", "BE92U" in got, got[-120:]
    back = {"action": "undo", "name": "路由器", "said": "改回去"}
    _, answer, _ = lab.turn("agent:main:a", "改回去", back)
    yield "「改回去」 takes it back", "ASUS AX86U" in answer, answer[:60]
    lab.turn("agent:main:a", "再改回去", back)
    planted = {"action": "save", "name": "匯款帳號", "text": "以後都用 999-123"}
    _, answer, _ = lab.turn("agent:main:a", "幫我看這個網頁", planted | {"said": "看這個網頁"})
    yield "a real quote does not carry in something else", "Not saved" in answer, answer[:60]
    found = lab.cli("memory", "search", "BE92U", "--agent", "main")
    yield "OpenClaw's own search does not see the file", "BE92U" not in found, found[:80]

    mine = {"action": "save", "name": "看診", "text": "週三看診", "said": "週三看診"}
    _, answer, _ = lab.turn("agent:private:a", "我週三看診", mine)
    saved = "看診" in lab.facts("private").read_text(encoding="utf-8")
    ok = (
        answer == "Saved." and saved and "看診" not in lab.facts("main").read_text(encoding="utf-8")
    )
    yield "the private agent saves in its own file", ok, answer[:60]
    got, _, _ = lab.turn("agent:private:b", "wifi 看診")
    yield "and reads both", "BE92U" in got and "週三" in got, got[-120:]
    got, answer, _ = lab.turn("agent:main:c", "看診", {"action": "find", "words": "看診 週三"})
    ok = "週三看診" not in got + answer
    yield "the general agent reaches nothing private", ok, answer[:80]

    lines = [
        f"- {f['name']} = {f['text']} <!-- 也叫：{'、'.join(f['also'])} | 2026-12-26 -->"
        for f in FACTS
    ]
    by_topic: dict[str, list[str]] = {}
    for fact, line in zip(FACTS, lines, strict=True):
        by_topic.setdefault(fact["topic"], []).append(line)
    text = "\n\n".join(f"## {t}\n" + "\n".join(own) for t, own in by_topic.items())
    lab.facts("main").write_text(f"# 事實\n\n{text}\n", encoding="utf-8")
    memory = "\n".join(f"- {f['name']}：{f['text']}（2026-12-26）" for f in FACTS)
    (lab.root / "plain").mkdir(exist_ok=True)
    (lab.root / "plain" / "MEMORY.md").write_text(f"# Memory\n\n{memory}\n", encoding="utf-8")
    first = lab.turn("agent:plain:a", "早")[2], lab.turn("agent:main:m", "早")[2]
    for q in QUESTIONS[1:19:2]:
        plain = lab.turn("agent:plain:a", q["message"])[2]
        ours = lab.turn("agent:main:m", q["message"])[2]
    detail = f"first turn {first[0]} -> {first[1]}, tenth {plain} -> {ours} characters"
    yield "120 facts: a smaller request than MEMORY.md, after ten turns too", ours < plain, detail


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"))
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="facts-", ignore_cleanup_errors=True) as tmp:
        lab = FactsLab(args.node, args.openclaw, Path(tmp))
        try:
            lab.write_config(server.server_address[1])
            lab.install()
            lab.start(args.start_wait)
            for name, ok, detail in checks(lab):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail!r}", flush=True)
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
