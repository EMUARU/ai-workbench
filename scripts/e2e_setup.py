"""Install everything on this computer for real, twice, change an answer, and remove it.

For a throw-away computer (CI, a container): it downloads Node, OpenClaw and Claude Code and
registers programs that start by themselves. Nothing is signed in and no model is called.

    python scripts/e2e_setup.py ROOT [--stay] [--speech FILE.wav]

Run it with the Python that has ai-workbench.

--stay leaves it installed and running. --speech also installs dictation (about 2 GB) and has
it write down that recording.
"""

from __future__ import annotations

import hashlib
import json
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from ai_workbench.setup.__main__ import main as setup
from ai_workbench.setup.layout import Layout
from ai_workbench.setup.service import running
from ai_workbench.voice import ear

GIVEN = {
    "chatgpt": True,
    "claude": True,
    "reports": True,
    "prep": True,
    "timezone": "Asia/Tokyo",
    "assistant_name": "小光",
}


LESS = {"private": False, "reports": False, "prep": False, "quiet_end": "07:30"}


def check(what: str, ok: object) -> None:
    print(f"{'ok  ' if ok else 'FAIL'} {what}", flush=True)
    if not ok:
        raise SystemExit(1)


def tree(folder: Path) -> str:
    digest = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        digest.update(str(p.relative_to(folder)).encode())
        digest.update(p.read_bytes() if p.is_file() else b"")
    return digest.hexdigest()


KILLED = """
import os, sys, time
from pathlib import Path
from ai_workbench.setup import service
keep = service.end_together()
sleeper = "import time; time.sleep(3); open(sys.argv[1], 'w').close()"
child = service._Child(
    [sys.executable, "-c", "import sys;" + sleeper, sys.argv[1]], Path(sys.argv[1] + ".log")
)
child.start()
os._exit(1)
"""


def dictation(at: Layout, apply: Callable[..., int], recording: str) -> None:
    """The command OpenClaw was given, with a real recording and the real model."""
    check("dictation is installed", apply(voice=True) > 0)
    check("nothing to do after that", apply(voice=True) == 0)
    media = json.loads(at.openclaw_json.read_text("utf-8"))["tools"]["media"]
    model = media["models"][0]
    cmd = [model["command"], *model["args"]]
    cmd[-1] = str(Path(recording).resolve())
    for turn in ("the first time", "again"):
        start = time.monotonic()
        res = subprocess.run(cmd, capture_output=True, timeout=model["timeoutSeconds"])  # noqa: S603
        text = res.stdout.decode("utf-8").strip()
        took = f"{time.monotonic() - start:.0f} s"
        print(f"     heard {turn} in {took}: {text} {res.stderr.decode('utf-8', 'replace')[-300:]}")
        check(f"dictation wrote words down {turn}", res.returncode == 0 and len(text) > 3)
    check("it stays ready", ear.call(at.voice, {"ping": True}) is not None)


def main() -> None:
    at = Layout(Path(sys.argv[1]).resolve())
    at.root.mkdir(parents=True, exist_ok=True)
    # somebody's own OpenClaw, which must come out exactly as it went in
    theirs = Path.home() / ".openclaw"
    theirs.mkdir(exist_ok=True)
    (theirs / "openclaw.json").write_text('{"gateway": {"port": 18789}}', "utf-8")
    before = tree(theirs)
    # and somebody else's panel, which keeps its address
    other = socket.create_server(("127.0.0.1", 8765))
    asked = at.root / "asked.json"

    def apply(**given: object) -> int:
        """How many steps had work."""
        asked.write_text(json.dumps(given), "utf-8")
        cmd = [sys.executable, "-m", "ai_workbench.setup", "--root", str(at.root)]
        out = subprocess.run(  # noqa: S603
            [*cmd, "apply", "--answers", str(asked)],
            stdout=subprocess.PIPE,
            encoding="utf-8",
            check=False,
        )
        print(out.stdout, flush=True)
        check("setup finished", out.returncode == 0)
        return int(out.stdout.strip().splitlines()[-1].split("做了")[1].split()[0])

    start = time.monotonic()
    apply(**GIVEN)
    print(f"first run: {time.monotonic() - start:.0f} s")
    check("a second run has nothing to do", apply() == 0)

    def openclaw(*args: str) -> dict:
        out = subprocess.run(  # noqa: S603
            [str(at.openclaw), *args, "--json"], capture_output=True, encoding="utf-8", check=False
        ).stdout
        return json.loads(out[out.index("{") :])

    plugins = {p["id"]: p for p in openclaw("plugins", "list")["plugins"]}
    for name in ("card-page", "facts", "per-turn-router"):
        check(f"plugin {name} is on", plugins[name]["enabled"])
    jobs = json.dumps(openclaw("automations", "list", "--all"), ensure_ascii=False)
    check("three reports are planned", jobs.count('"name": "祕書：') == 3)
    saved = json.loads((at.config / "answers.json").read_text("utf-8"))
    panel = f"http://127.0.0.1:{saved['panel_port']}/"
    check("the panel left the taken port alone", saved["panel_port"] != 8765)
    other.close()
    with urllib.request.urlopen(panel, timeout=10) as page:
        check("the panel opens", page.status == 200)
    unread, end = ["everything"], time.monotonic() + 180  # the first look outside takes a moment
    while unread and time.monotonic() < end:
        time.sleep(2)
        with urllib.request.urlopen(  # noqa: S310
            f"http://127.0.0.1:{saved['panel_port']}/api/state", timeout=30
        ) as said:
            state = json.load(said)
        unread = [k for k, v in state.items() if isinstance(v, dict) and v.get("ok") is False]
    check(f"the panel can read everything {unread}", not unread)
    check("the panel has the page of what is remembered", state["facts"] is True)
    doctor = [sys.executable, "-m", "ai_workbench.doctor", "check", "--config"]
    check("doctor finds nothing", subprocess.call([*doctor, str(at.doctor_toml)]) == 0)  # noqa: S603

    # what the owner wrote stays, also when an answer changes next to it
    text = at.secretary_toml.read_text("utf-8")
    text = text.replace('quiet_start = "23:00"', 'quiet_start = "22:15"  # 我改的')
    at.secretary_toml.write_text(text, "utf-8")
    rules = at.workspace("main") / "AGENTS.md"
    rules.write_text(rules.read_text("utf-8") + "\n我自己加的一行\n", "utf-8")
    check("changing an answer has work", apply(**LESS) > 0)
    text = at.secretary_toml.read_text("utf-8")
    check("my own edit is still there", 'quiet_start = "22:15"  # 我改的' in text)
    check("the new answer is there", 'quiet_end = "07:30"' in text)
    check("my own rule is still there", "我自己加的一行" in rules.read_text("utf-8"))
    agents = json.loads(at.openclaw_json.read_text("utf-8"))["agents"]["entries"]
    check("the private conversation is off", list(agents) == ["main"])
    jobs = json.dumps(openclaw("automations", "list", "--all"), ensure_ascii=False)
    check("the reports are gone", "祕書：" not in jobs)
    check("nothing to do after that", apply() == 0)

    late = at.root / "still-alive"
    subprocess.call([sys.executable, "-c", KILLED, str(late)])  # noqa: S603
    time.sleep(5)
    check("what we start ends when we are killed", not late.exists())

    check("somebody else's OpenClaw is untouched", tree(theirs) == before)
    if "--speech" in sys.argv:
        dictation(at, apply, sys.argv[sys.argv.index("--speech") + 1])
    if "--stay" in sys.argv:
        return
    check("remove works", setup(["--root", str(at.root), "remove"]) == 0)
    check("nothing runs any more", not running(at))
    check("dictation ended too", ear.call(at.voice, {"ping": True}) is None)
    check("the settings stay", at.secretary_toml.is_file())


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
