"""What the chief remembers, for the owner to look at and put right (docs/panel.md).

The facts plugin (docs/facts.md) keeps one line per fact. Its own command line does every
look and change here, so that there is one way to lock the file and to write its log. No
model is called. Only the facts of the chat's own agent are reachable: which file that is
comes from OpenClaw's settings, never from the phone, and a private one is refused.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from ai_workbench.panel.chat import ChatError
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

_HERE = Path(__file__).resolve()
_PLUGIN = Path("plugins", "facts", "cli.mjs")
CLI = _HERE.parents[1] / "setup" / "bundle" / _PLUGIN  # in an installed copy
if not CLI.is_file():
    CLI = _HERE.parents[3] / _PLUGIN  # in the repo
WAIT_S = 15.0  # it waits up to 6 s for another writer
MOST = 2000
MAX_TEXT = 4000
WHY = {"nothing changed": "nothing", "changed": "changed", "twice": "twice"}
PROJECT = "專案："  # how the plugin names the topic of a project
_LINE = re.compile(r"[^\x00-\x1f\x7f\u2028\u2029\ud800-\udfff]{1,200}")


def file(cfg: SecretaryConfig) -> Path | None:
    """The facts of the agent the owner chats with; None when there are none to show."""
    try:
        data = json.loads(Path(cfg.openclaw_config).read_text(encoding="utf-8-sig"))
        entry = data["plugins"]["entries"]["facts"]
        name = cfg.panel_chat_session.split(":")[1]
        agent = entry["config"]["agents"][name]
        if entry.get("enabled") is not True or name == "private" or agent.get("private"):
            return None
        path = Path(agent["file"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
        return None
    return path if path.is_absolute() else None


def offered(cfg: SecretaryConfig) -> bool:
    return bool(cfg.panel_chat and file(cfg) and CLI.is_file() and shutil.which("node"))


def _run(action: str, *args: str) -> subprocess.CompletedProcess:
    node = shutil.which("node")
    if not node:
        raise ChatError("broken")
    try:
        return subprocess.run(  # noqa: S603 - no shell; the words are arguments
            [node, str(CLI), action, *args],
            capture_output=True, encoding="utf-8", timeout=WAIT_S, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )  # fmt: skip
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ChatError("broken") from None


def _all(path: Path) -> list[dict]:
    done = _run("list", str(path))
    try:
        found = json.loads(done.stdout) if done.returncode == 0 else None
        return [
            {
                "name": str(f["name"]), "text": str(f["text"]), "topic": str(f["topic"]),
                "date": str(f["date"]), "also": [str(w) for w in f["also"]],
            }
            for f in found[:MOST]
        ]  # fmt: skip
    except (ValueError, KeyError, TypeError):
        raise ChatError("broken") from None


def listing(cfg: SecretaryConfig, body: object = None) -> dict:
    """Every fact, and the topics one can be moved to: those there are, and each project."""
    if not offered(cfg):
        raise ChatError("nofacts")
    found = _all(file(cfg))
    topics = dict.fromkeys(f["topic"] for f in found if f["topic"])
    if cfg.panel_cards:
        try:
            spaces = CommitmentStore(cfg.commitments_file).spaces().values()
        except (OSError, ValueError, TypeError, KeyError):
            spaces = []
        topics |= dict.fromkeys(PROJECT + s.name for s in spaces if s.status == "open")
    return {"facts": found, "topics": [*topics]}


def change(cfg: SecretaryConfig, body: object) -> dict:
    """Move, undo or remove one fact. ``seen`` is the topic and text the owner looked at, None
    when it was gone: the plugin compares them while it holds the file, so that something
    the chief wrote meanwhile is never touched."""
    if not isinstance(body, dict):
        raise ChatError("bad")
    op, name, seen, topic = (body.get(k) for k in ("op", "name", "seen", "topic"))
    if op not in ("move", "undo", "remove") or not isinstance(name, str):
        raise ChatError("bad")
    if not _LINE.fullmatch(name) or not (seen is None or isinstance(seen, dict)):
        raise ChatError("bad")
    seen = {k: seen.get(k) for k in ("topic", "text")} if seen else {}
    if not all(isinstance(v, str) and len(v) <= MAX_TEXT for v in seen.values()):
        raise ChatError("bad")
    known = listing(cfg)
    if op == "move" and topic not in known["topics"]:
        raise ChatError("bad")
    where = [topic] if op == "move" else []
    done = _run(op, str(file(cfg)), name, *where, "--seen", json.dumps(seen))
    if done.returncode == 1 and (why := WHY.get(done.stdout.strip())):
        raise ChatError(why)
    if done.returncode:
        raise ChatError("broken")
    return listing(cfg)
