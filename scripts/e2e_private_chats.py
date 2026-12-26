"""Checks against a real OpenClaw that private conversations really go (#154, ADR 0008).

    python scripts/e2e_private_chats.py --openclaw <install folder>/openclaw.mjs [--node NODE]

A second Gateway on a free port with a temporary state folder and a fake model: no real
model is called and the owner's OpenClaw is not touched. The words are looked for in every
table of OpenClaw's databases. Run it before every OpenClaw update.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from datetime import UTC, datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path

from e2e_cards import Model
from e2e_per_turn import Lab, seconds

from ai_workbench.panel import chat
from ai_workbench.panel.gateway import STOP
from ai_workbench.secretary import private_chats
from ai_workbench.secretary.config import SecretaryConfig

# Pieces of the word index that SQLite has not tidied up yet: single words without order,
# marked as deleted. OpenClaw does not find them; see docs/private-general.md.
INDEX_LEFTOVERS = "session_transcript_fts_data"
UNPACK = "process.stdout.write(require('zlib').zstdDecompressSync(require('fs').readFileSync(0)))"
COLD = "agent:private:panel-cold"


def tables(root: Path, word: str) -> list[str]:
    """Where a word still is: table names, and files outside the databases."""
    found = []
    for db in (root / "state").rglob("*.sqlite"):
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        con.text_factory = bytes
        names = [n.decode() for (n,) in con.execute("select name from sqlite_master")]
        for name in names:
            try:
                rows = con.execute(f'select * from "{name}"').fetchall()  # noqa: S608
            except sqlite3.Error:
                continue  # an index, or a table of an extension that is not loaded here
            values = (v if isinstance(v, bytes) else str(v).encode() for r in rows for v in r)
            if name != INDEX_LEFTOVERS and any(word.encode() in v for v in values):
                found.append(name)
        con.close()
    for f in (root / "state").rglob("*"):
        if f.is_file() and ".sqlite" not in f.name and word.encode() in f.read_bytes():
            found.append(f.name)
    return found


def packed(root: Path, node: str, word: str) -> list[str]:
    """Compressed files with a word in them."""
    found = []
    for f in (root / "state").rglob("*.zst"):
        argv = [node, "-e", UNPACK]
        res = subprocess.run(argv, input=f.read_bytes(), capture_output=True, check=True)  # noqa: S603
        if word.encode() in res.stdout:
            found.append(f.name)
    return found


def make_old(root: Path, days: int) -> None:
    """Moves every private conversation back in time, while OpenClaw is stopped."""
    at = int((time.time() - days * 86400) * 1000)
    [db] = (root / "state" / "agents" / "private").rglob("openclaw-agent.sqlite")
    con = sqlite3.connect(db)
    for table in ("session_nodes", "session_windows", "transcript_events"):
        for _, column, kind, *_ in con.execute(f"pragma table_info({table})").fetchall():
            if kind == "INTEGER" and column.endswith("_at"):
                con.execute(f"update {table} set {column} = ? where {column} > 1", (at,))  # noqa: S608
    for key, entry in con.execute("select session_key, entry_json from session_nodes").fetchall():
        entry = re.sub(r"\b1[78]\d{11}\b", str(at), entry)
        con.execute("update session_nodes set entry_json = ? where session_key = ?", (entry, key))
    con.commit()
    con.close()


def cold_checks(cfg: SecretaryConfig, root: Path, node: str):
    """What OpenClaw packed into files before the limit was switched on."""
    end = time.monotonic() + 150
    while not packed(root, node, "zebracold") and time.monotonic() < end:
        time.sleep(5)
    yield "OpenClaw packed the old one", bool(packed(root, node, "zebracold")), ""
    with chat._gateway(cfg, STOP, 90.0) as gw:
        later = datetime.now(UTC) + timedelta(hours=2)
        left = private_chats.sweep(gw.call, cfg, later)
        yield "its file stays with it", left == (0, 0) and bool(packed(root, node, "zebracold")), ""
        got = private_chats.expire(gw.call, cfg, datetime.now(UTC))
        left = private_chats.sweep(gw.call, cfg, later)
        cold = list((root / "state/agents/private/sessions/cold").iterdir())
        yield "and goes with it", got[0] >= 1 and left == (0, 0) and not cold, f"{got} {cold}"
    end = time.monotonic() + 180
    while packed(root, node, "zebracold") and time.monotonic() < end:
        time.sleep(5)
    left = packed(root, node, "zebracold") + tables(root, "zebracold")
    yield "nothing is left anywhere", not left, str(left)


def copies(root: Path) -> int:
    """Compressed copies of deleted conversations: files and rows."""
    n = sum(1 for f in (root / "state").rglob("*.deleted.*"))
    for db in (root / "state").rglob("openclaw-agent.sqlite"):
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        n += con.execute("select count(*) from session_transcript_archives").fetchone()[0]
        con.close()
    return n


def checks(cfg: SecretaryConfig, root: Path):
    with chat._gateway(cfg, STOP, 90.0) as gw:

        def say(key: str, word: str) -> None:
            run = uuid.uuid4().hex
            gw.call("chat.send", {"sessionKey": key, "message": word, "idempotencyKey": run})
            gw.call("agent.wait", {"runId": run, "timeoutMs": 60_000})

        words = {
            "agent:private:main": "zebramain",
            "agent:private:panel-1": "zebraone",
            "agent:private:panel-2": "zebratwo",
            "agent:main:main": "zebrageneral",
        }
        for key, word in words.items():
            say(key, word)
        two = "agent:private:panel-2"
        sid = {r["key"]: r["sessionId"] for r in private_chats.rows(gw.call, "private")}[two]
        gw.call("sessions.patch", {"key": two, "archived": True, "expectedSessionId": sid})
        time.sleep(2)
        yield "the words are there first", all(tables(root, w) for w in words.values()), ""
        listed = [r["key"] for r in private_chats.rows(gw.call, "private")]
        yield "all are listed, archived too", len(listed) == 3, ", ".join(listed)

        now = datetime.now(UTC)
        got = private_chats.expire(gw.call, cfg, now + timedelta(days=29))
        yield "29 days later all stay", got == (0, 0) and bool(tables(root, "zebraone")), str(got)
        n = private_chats.forget_now(gw.call, cfg, "agent:private:panel-1")
        left = tables(root, "zebraone")
        yield "one is deleted at once", n == 1 and not left, str(left)
        yield "the others are still there", bool(tables(root, "zebratwo")), ""

        got = private_chats.expire(gw.call, cfg, now + timedelta(days=31))
        left = {w: tables(root, w) for w in ("zebramain", "zebratwo")}
        yield "31 days later the rest is gone", got == (2, 0) and not any(left.values()), str(left)
        yield "the general one is untouched", bool(tables(root, "zebrageneral")), ""
        got = private_chats.expire(gw.call, cfg, now + timedelta(days=62))
        yield "an emptied main one is left alone", got == (0, 0), str(got)
        say("agent:private:main", "zebraagain")
        say(COLD, "zebracold")  # for cold_checks; the connection does not outlive the wait below
        yield "and can be used again", bool(tables(root, "zebraagain")), ""
        end = time.monotonic() + 180
        while copies(root) and time.monotonic() < end:
            time.sleep(5)
        yield "OpenClaw's copies go too", copies(root) == 0, f"{copies(root)} left"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="private-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        cfg = SecretaryConfig(openclaw_config=str(lab.config), private_keep_days=30)
        try:
            lab.write_config(model.server_address[1])
            data = json.loads(lab.config.read_text(encoding="utf-8"))
            data["session"] = {"maintenance": {"resetArchiveRetention": "1m"}}
            lab.config.write_text(json.dumps(data), encoding="utf-8")
            lab.start(args.start_wait)
            for name, ok, detail in checks(cfg, Path(tmp)):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
            lab.gateway.terminate()
            lab.gateway.wait()
            make_old(Path(tmp), 40)
            lab.start(args.start_wait)
            for name, ok, detail in cold_checks(cfg, Path(tmp), args.node):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
