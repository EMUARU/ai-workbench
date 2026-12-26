"""Sentences the owner pinned in the chat (docs/panel.md): a short list beside the owner's
other one, each with the way back to where it was said. No model reads or writes it."""

from __future__ import annotations

import contextlib
import json
import re
from datetime import datetime
from pathlib import Path

from ai_workbench import filelock
from ai_workbench.panel import chat, find
from ai_workbench.secretary import cards
from ai_workbench.secretary.config import SecretaryConfig

MOST = 30  # as many as the page gets (view.MAX_ITEMS)
MAX_TEXT = 500
WAIT_S = 5.0
_ABOUT = re.compile(r"(?:C\d{4}-\d{1,6}|S\d{1,6})?")
_KEYS = {"id", "text", "who", "said", "card", "message", "session", "at"}


def file(cfg: SecretaryConfig) -> Path:
    return Path(cfg.commitments_file).with_name("pins.json")


def _read(path: Path) -> list[dict]:
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(rows, list) or not all(
        isinstance(r, dict) and r.keys() >= _KEYS for r in rows
    ):
        raise ValueError("pins")
    return rows


def shown(cfg: SecretaryConfig) -> list[dict]:
    """The newest first."""
    return _read(file(cfg))[::-1]


def change(cfg: SecretaryConfig, body: object, now: datetime) -> dict:
    """``pin`` a sentence, or ``unpin`` it. The same one twice changes nothing."""
    if not isinstance(body, dict):
        raise chat.ChatError("bad")
    op, pid = body.get("op"), body.get("id")
    if op not in ("pin", "unpin") or not isinstance(pid, str) or not chat._ID.fullmatch(pid):
        raise chat.ChatError("bad")
    new = _pin(body, now) if op == "pin" else None
    path = file(cfg)
    if not path.parent.is_dir():
        raise chat.ChatError("broken")  # a wrong setting; not a place for a new list
    with filelock.locked(path, WAIT_S):
        rows = _read(path)
        kept = [r for r in rows if r["id"] != pid]
        if new:
            # Sent again, also as a new one: the answer to the first may have been lost.
            same = ("card", "message", "text")
            if old := next((r for r in rows if all(r[k] == new[k] for k in same)), None):
                return {"id": old["id"]}
            if len(kept) < len(rows):
                raise chat.ChatError("bad")
            if len(rows) >= MOST:
                raise chat.ChatError("full")
            kept.append(new)
        if len(kept) != len(rows):
            _write(path, kept)
    return {"id": pid}


def _pin(body: dict, now: datetime) -> dict:
    row = {k: body.get(k) for k in _KEYS - {"at"}}
    if not all(isinstance(v, str) for v in row.values()):
        raise chat.ChatError("bad")
    row["text"] = " ".join(row["text"].encode(errors="replace").decode().split())[:MAX_TEXT]
    if not row["text"] or row["who"] not in ("me", "them") or not _ABOUT.fullmatch(row["card"]):
        raise chat.ChatError("bad")
    if not find._MESSAGE.fullmatch(row["message"]):
        raise chat.ChatError("bad")
    if row["session"] and not chat._SESSION.fullmatch(row["session"]):
        raise chat.ChatError("bad")
    try:
        datetime.fromisoformat(row["said"])
    except ValueError:
        raise chat.ChatError("bad") from None
    return row | {"at": now.isoformat()}


def _write(path: Path, rows: list[dict]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        cards._replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink(missing_ok=True)
