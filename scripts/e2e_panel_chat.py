"""End-to-end check of the panel's chat on a real OpenClaw install (#63, ADR 0025).

    python scripts/e2e_panel_chat.py --openclaw path/to/node_modules/openclaw/openclaw.mjs

Starts its own Gateway with a temporary state folder (like ``e2e_per_turn.py``) and a slow
fake model, and the panel in front of it. No real settings, sign-ins or models are used.
Exit code 0: every check passed.
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import math
import shutil
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from e2e_per_turn import Lab, seconds

from ai_workbench.panel import chat, files, server
from ai_workbench.panel.chat import _gateway
from ai_workbench.secretary.config import SecretaryConfig

WORDS = ["先說", "一句，", "再說", "第二句，", "最後", "說完。"]
FULL = "".join(WORDS)
# A small grey square.
JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDABALDA4MChAODQ4SERATGCgaGBYWGDEjJR0oOjM9PDkzODdASFxOQERXRT"
    "c4UG1RV19iZ2hnPk1xeXBkeFxlZ2P/wAALCAAIAAgBAREA/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL"
    "/8QAtRAAAgEDAwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJi"
    "coKSo0NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ip"
    "qrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/9oACAEBAAA/ACv/2Q=="
)
LOOK = ["等我", "看一下", "紀錄。"]


class Slow(BaseHTTPRequestHandler):
    calls = 0
    words, gap_s = WORDS, 0.3
    heard = ""  # the last question, whole
    photos = 0  # in the last question, with what came before it
    look = False  # say something, use a tool, then answer

    def do_POST(self):  # noqa: N802
        type(self).calls += 1
        asked = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))))
        type(self).heard = json.dumps(asked, ensure_ascii=False)
        type(self).photos = json.dumps(asked).count("data:image/jpeg")
        look = self.look and asked["messages"][-1].get("role") != "tool"
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        try:
            deltas = [{"role": "assistant", "content": w} for w in (LOOK if look else self.words)]
            if look:
                call = {"name": "read", "arguments": '{"path": "AGENTS.md"}'}
                tool = {"index": 0, "id": f"c{self.calls}", "type": "function", "function": call}
                deltas.append({"tool_calls": [tool]})
            for delta in [*deltas, {}]:
                end = None if delta else "tool_calls" if look else "stop"
                choice = {"index": 0, "delta": delta, "finish_reason": end}
                base = {"id": "x", "object": "chat.completion.chunk", "created": 1, "model": "g1"}
                chunk = json.dumps(base | {"choices": [choice]})
                self.wfile.write(f"data: {chunk}\n\n".encode())
                self.wfile.flush()
                time.sleep(self.gap_s)
            self.wfile.write(b"data: [DONE]\n\n")
        except OSError:
            pass  # the answer was stopped

    def log_message(self, *args):
        pass


class Phone:
    """What the page does: listens, and keeps the picture and the words being said."""

    def __init__(self, port: int) -> None:
        self.port, self.talk, self.saying, self.said = port, {}, "", []
        self.twice: list[str] = []  # words that stood on the screen two times
        self.conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        self.conn.request("GET", "/api/chat?cards=1")
        self.res = self.conn.getresponse()
        threading.Thread(target=self._listen, daemon=True).start()
        self.until(lambda: self.talk)

    def _listen(self) -> None:
        name = ""
        try:
            while line := self.res.fp.readline().decode():
                if line.startswith("event: "):
                    name = line[7:].strip()
                elif line.startswith("data: "):
                    self.heard(name, json.loads(line[6:]))
        except (OSError, ValueError, AttributeError):
            pass  # closed by leave()

    def heard(self, kind: str, data: dict) -> None:
        if kind == "talk":
            self.saying, self.talk = data["saying"], data
        elif kind == "say":
            self.saying = ("" if data["anew"] else self.saying) + data["add"]
        now = self.saying.join(self.answer())
        self.twice += [w for w in ("紀錄。", "說完。") if now.count(w) > 1]
        if self.saying:
            self.said.append(self.saying)

    def answer(self) -> list[str]:
        """What has been saved of the answer to the last message, and an empty end."""
        saved: list[str] = []
        for m in self.talk["messages"]:
            saved = [] if m["who"] == "me" else [*saved, m["text"]]
        return ["\n".join(saved) + "\n", ""]

    def leave(self) -> None:
        self.conn.close()
        self.res.close()

    def until(self, true, wait_s: float = 40) -> bool:
        end = time.monotonic() + wait_s
        while time.monotonic() < end:
            if true():
                return True
            time.sleep(0.05)
        return False

    def post(self, path: str, body: dict) -> tuple[int, str]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        head = {"X-Panel": "1", "Content-Type": "application/json"}
        conn.request("POST", f"/api/chat/{path}", json.dumps(body), head)
        res = conn.getresponse()
        return res.status, json.loads(res.read())["why"]

    def texts(self, who: str) -> list[str]:
        return [m["text"] for m in self.talk["messages"] if m["who"] == who]


def message(text: str, session: str) -> dict:
    return {"id": uuid.uuid4().hex, "text": text, "session": session}


def checks(port: int, cfg: SecretaryConfig, reset, home: Path):
    """Yields (what must hold, whether it did, detail)."""
    p = Phone(port)
    one = message("第一句", p.talk["session"])
    start = time.monotonic()
    got = p.post("send", one)
    took = time.monotonic() - start
    yield "a message is taken", got == (200, ""), f"{got}, {took * 1000:.0f} ms"
    p.until(lambda: p.texts("them") and not p.talk["busy"])
    grew = all(FULL.startswith(s) for s in p.said) and len(set(p.said)) >= 3
    yield "the answer grows word by word, in order", grew, str(p.said[-3:])
    yield "the whole answer stays", p.texts("them") == [FULL], str(p.texts("them"))

    before = Slow.calls
    two = message("第二句", p.talk["session"])
    replies = [p.post("send", two) for _ in range(3)]
    p.until(lambda: len(p.texts("them")) == 2 and not p.talk["busy"])
    replies.append(p.post("send", two))
    time.sleep(1)
    ok = p.texts("me").count("第二句") == 1 and Slow.calls == before + 1
    yield "sent four times, taken once", ok, f"{replies}, {Slow.calls - before} model calls"

    p.post("send", message("第三句", p.talk["session"]))
    p.until(lambda: p.saying)
    p.leave()
    time.sleep(1)
    q = Phone(port)
    joined = q.talk["busy"] and q.saying
    q.until(lambda: len(q.texts("them")) == 3 and not q.talk["busy"])
    ok = bool(joined) and q.texts("them")[-1] == FULL
    ok = ok and all(FULL.startswith(s) for s in q.said)
    yield "left in the middle and back: nothing lost, nothing twice", ok, str(q.said[:2])

    q.post("send", message("第四句", q.talk["session"]))
    q.until(lambda: q.saying)
    q.until(lambda: q.talk["run"])
    q.post("send", message("排隊的一句", q.talk["session"]))
    stopped = q.post("stop", {"run": q.talk["run"]})
    ok = q.until(lambda: not q.talk["busy"] and "排隊的一句" in q.texts("me"), 15)
    ok = ok and stopped == (200, "") and q.texts("them")[-2] != FULL and q.texts("them")[-1] == FULL
    yield "stop ends the answer, the next message is still answered", ok, str(q.texts("them")[-2:])

    # Faster than the Gateway sends: a picture then often holds words still on their way.
    Slow.words, Slow.gap_s = [f"字{n:03}，" for n in range(100)], 0.03
    fast, many = "".join(Slow.words), [q]
    q.said.clear()
    q.post("send", message("說快一點", q.talk["session"]))
    q.until(lambda: q.saying)
    for _ in range(3):
        time.sleep(0.4)
        many.append(Phone(port))
    q.until(lambda: q.texts("them")[-1:] == [fast] and not q.talk["busy"])
    wrong = [s[-24:] for one in many for s in one.said if not fast.startswith(s)]
    ok = not wrong and q.texts("them")[-1] == fast and all(len(one.said) > 3 for one in many)
    yield "a fast answer, phones that join halfway: nothing twice", ok, str(wrong[:2])
    for one in many[1:]:
        one.leave()
    Slow.words, Slow.gap_s = WORDS, 0.3

    Slow.look = True
    q.twice.clear()
    q.post("send", message("查一下", q.talk["session"]))
    q.until(lambda: q.saying)
    r = Phone(port)
    q.until(lambda: q.texts("them")[-1:] == [FULL] and not q.talk["busy"])
    both = "".join(q.answer())
    ok = not q.twice and not r.twice and "".join(LOOK) in both and FULL in both
    yield "words before and after a tool: each stands there once", ok, str(q.twice + r.twice)
    r.leave()
    Slow.look = False

    photo = base64.b64encode(JPEG).decode()
    seen = message("看照片", q.talk["session"]) | {"photos": [photo, photo]}
    bare = message("", q.talk["session"]) | {"photos": [photo]}
    before = Slow.calls
    replies = [q.post("send", seen)]
    q.until(lambda: q.talk["busy"])
    replies.append(q.post("send", bare))  # it answers: photos have to wait
    q.until(lambda: not q.talk["busy"])
    replies += [q.post("send", m) for m in (seen, bare)]

    def rows() -> dict:
        return {m["sent"]: m["photos"] for m in q.talk["messages"] if m["photos"]}

    want = {seen["id"]: 2, bare["id"]: 1}
    ok = q.until(lambda: rows() == want and Slow.calls == before + 2 and not q.talk["busy"])
    time.sleep(2)  # a second copy would come now
    ok = ok and [r[1] for r in replies] == ["", "busy", "", ""]
    ok = ok and rows() == want and Slow.calls == before + 2 and Slow.photos == 3
    found = f"{replies}, {list(rows().values())}, the model saw {Slow.photos}"
    yield "photos arrive once, not during an answer, and the model sees them", ok, found

    whole = bytes(range(256)) * (chat.MAX_ALL // 2 // 256)
    big = [{"name": n, "data": base64.b64encode(whole).decode()} for n in ("週報 12%.bin", "b.bin")]
    before, start = Slow.calls, time.monotonic()
    got = q.post("send", message("看檔案", q.talk["session"]) | {"files": big})
    took = time.monotonic() - start
    q.until(lambda: Slow.calls == before + 1 and not q.talk["busy"])
    names = [m["names"] for m in q.talk["messages"] if m["files"]]
    kept = {f.read_bytes() for f in home.rglob("*.bin")}
    ok = got == (200, "") and names == [["週報 12%.bin", "b.bin"]] and kept == {whole}
    told = Slow.heard.count("media/inbound/") + Slow.heard.count("media://inbound/")
    yield (
        "18 MB of files arrive whole, the model is told where",
        ok and told >= 2,
        (f"{got}, {took:.1f} s, {names}, told {told} times"),
    )

    made = home / "main" / "匯出.csv"
    made.write_bytes(b"a,1\n" * 200_000)
    words, Slow.words = Slow.words, ["做好了\n\n", f"MEDIA:{made}"]
    q.post("send", message("做一個檔案", q.talk["session"]))
    q.until(lambda: any(m.get("given") for m in q.talk["messages"]) and not q.talk["busy"])
    Slow.words = words
    given = [g for m in q.talk["messages"] for g in m["given"]]
    listed = [(f["who"], f["file"]["name"]) for f in files.listing(cfg)["items"]]
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    conn.request("GET", f"/api/file?card=&id={given[0]['file'] if given else ''}")
    res = conn.getresponse()
    ok = res.read() == made.read_bytes()
    ok = ok and res.getheader("Content-Disposition", "").startswith("attachment;")
    ok = ok and listed[:1] == [("them", "匯出.csv")] and ("me", "1 張照片") in listed
    yield "a file the chief made is listed and arrives whole", ok, f"{given}, {listed}"

    before = Slow.calls
    tone = bytes(int(127 + 60 * math.sin(i / 3)) for i in range(8000 * 40))
    got = chat.hear(cfg, {"sound": base64.b64encode(tone).decode()})
    ok = got == {"text": f"聽到 {len(tone)}"} and Slow.calls == before
    yield "40 seconds of sound arrive whole and come back as words, no model asked", ok, str(got)

    start = time.monotonic()
    warm = threading.Thread(target=chat.ready, args=(cfg,))
    warm.start()
    time.sleep(0.5)
    got = chat.hear(cfg, {"sound": base64.b64encode(tone).decode()})
    ok = got["text"] == f"聽到 {len(tone)}" and warm.is_alive()
    yield "words are heard while the recognizer is still loading", ok, str(got)
    warm.join()
    ready_s, start = time.monotonic() - start, time.monotonic()
    made = base64.b64decode(chat.aloud(cfg, {"text": "唸這一句。"})["sound"])
    ok = made[:4] == b"RIFF" and len(made) > 5 * 1600 and Slow.calls == before
    took = f"ready {ready_s:.2f} s, voice {time.monotonic() - start:.2f} s, {len(made)} bytes"
    yield "one sentence comes back as a sound of this computer's voice", ok, took

    said = len(q.said)
    with _gateway(cfg) as gw:
        rid = uuid.uuid4().hex
        params = {"sessionKey": "agent:private:main", "message": "祕密", "idempotencyKey": rid}
        gw.call("chat.send", params)
        time.sleep(5)
        history = gw.call("chat.history", {"sessionKey": "agent:private:main"})
    ok = FULL in json.dumps(history, ensure_ascii=False) and len(q.said) == said
    ok = ok and "祕密" not in json.dumps(q.talk, ensure_ascii=False)
    yield "the private conversation talks, the phone hears nothing", ok, ""

    before = Slow.calls
    reset()
    fresh = q.until(lambda: [m["who"] for m in q.talk["messages"]][-1:] == ["line"], 10)
    got = q.post("send", two)
    time.sleep(2)
    ok = fresh and got == (200, "") and Slow.calls == before
    yield "a new chat shows at once; an old message sent again is not doubled", ok, str(got)
    got = q.post("send", message("給舊的那段", str(uuid.uuid4())))
    ok = got == (409, "moved") and Slow.calls == before
    yield "a message meant for a replaced conversation is refused", ok, str(got)
    q.leave()


def give_ears(config: Path, folder: Path) -> None:
    """A recognizer that only says how many samples it was given."""
    script = folder / "listen.py"
    script.write_text(
        "import sys, time, wave\nsys.stdout.reconfigure(encoding='utf-8')\n"
        "n = wave.open(sys.argv[1]).getnframes()\n"
        "time.sleep(2 * (n <= 16000))\n"  # one second of silence finds it still loading
        "print('聽到', n)\n",
        encoding="utf-8",
    )
    data = json.loads(config.read_text(encoding="utf-8"))
    model = {
        "type": "cli", "command": sys.executable, "capabilities": ["audio"],
        "args": [str(script), "{{AttachmentPath}}"], "timeoutSeconds": 45,
    }  # fmt: skip
    speak = folder / "speak.py"
    speak.write_text(
        "import sys, wave\nw = wave.open(sys.argv[2], 'wb')\n"
        "w.setparams((1, 2, 8000, 0, 'NONE', ''))\n"
        "w.writeframes(bytes(1600 * len(sys.argv[1])))\nw.close()\n",
        encoding="utf-8",
    )
    data["tts"] = {"auto": "off", "providers": {"tts-local-cli": {
        "command": sys.executable, "args": [str(speak), "{{Text}}", "{{OutputPath}}"],
        "outputFormat": "wav",
    }}}  # fmt: skip
    data.setdefault("tools", {})["media"] = {"models": [model], "audio": {"enabled": True}}
    config.write_text(json.dumps(data), encoding="utf-8")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="panel-chat-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        try:
            lab.write_config(model.server_address[1])
            give_ears(lab.config, Path(tmp))
            lab.start(args.start_wait)
            cfg = SecretaryConfig(
                panel_chat=True,
                panel_voice=True,
                openclaw_config=str(lab.config),
                panel_speaker="tts-local-cli",
            )
            site = server.make(cfg, 0)
            threading.Thread(target=site.serve_forever, daemon=True).start()

            def reset() -> None:  # what "new chat" does in OpenClaw's own page
                lab.rpc("sessions.reset", {"key": cfg.panel_chat_session, "reason": "new"})

            for name, ok, detail in checks(site.server_address[1], cfg, reset, Path(tmp)):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
