"""Private conversations go after ``private_keep_days`` days, or at once (ADR 0008, #154).

OpenClaw cannot do this by a setting: ``session.maintenance`` is for all agents together,
and ``pruneAfter`` only archives. So the watcher asks the Gateway once a day which private
conversations were last used before the limit, and deletes those. Seen on 2026.12.10
(``scripts/e2e_private_chats.py``):

- ``sessions.delete`` removes the words and their search rows, and leaves a compressed copy
  that goes after ``session.maintenance.resetArchiveRetention``; ``scopes audit`` checks it.
- An agent's main conversation cannot be deleted. It is emptied instead.
- ``session.maintenance.coldStorage`` (on unless switched off) packs what nobody used for 30
  days into files, and OpenClaw never removes those, not even with the conversation.
  ``sweep`` removes the ones that OpenClaw's database no longer points to.
- What was there before a ``/new`` or ``/reset`` is out of reach of both.

No text of a conversation is read, logged or written here: only keys and times.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ai_workbench.panel.gateway import GatewayError
from ai_workbench.secretary.config import SecretaryConfig

FILE = "private-chats.json"
CLEARED = "（以前的對話已刪除）"
STALE_DAYS = 3
PAGE = 200
# The second one is what a crash of OpenClaw leaves while it writes such a file.
PACKED = re.compile(r"[a-f0-9]{64}\.jsonl\.zst(\.[0-9a-f-]+\.tmp)?")
NEW_FILE_S = 3600  # OpenClaw writes a packed file before its database points to it
Call = Callable[[str, dict[str, Any]], dict]


class PrivateChatsError(Exception):
    """Nothing was deleted, or not all of it; the text can be shown."""


def _agent(cfg: SecretaryConfig) -> str:
    """The private agent, never the one of the owner's everyday chat."""
    name = cfg.private_agent
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        raise PrivateChatsError("private_agent 只能用小寫英文、數字、- 和 _")
    if name == "main" or cfg.panel_chat_session.startswith(f"agent:{name}:"):
        raise PrivateChatsError("private_agent 是一般對話的代理，不刪")
    return name


def keep_days(cfg: SecretaryConfig) -> float:
    days = cfg.private_keep_days
    if isinstance(days, bool) or not isinstance(days, int | float) or not 0 <= days <= 3650:
        raise PrivateChatsError("private_keep_days 要是 0（不刪）到 3650 之間的數字")
    return days


def _used(row: dict) -> float | None:
    """When it was last used, in ms. None: it cannot be told, so it is not called old."""
    for keys in (("lastInteractionAt", "lastActivityAt"), ("updatedAt",)):
        times = [t for t in map(row.get, keys) if type(t) in (int, float) and t > 0]
        if times:
            return max(times)
    return None


def rows(call: Call, agent: str, more: dict | None = None) -> list[dict]:
    """The agent's conversations, archived ones too, the longest unused first."""
    found: dict[str, dict] = {}
    for archived in (False, True):
        offset = 0
        while True:
            page_of = {"archived": archived, "limit": PAGE, "offset": offset}
            ask = {"agentId": agent} | page_of | (more or {})
            got = call("sessions.list", ask)
            page = got.get("sessions")
            if not isinstance(page, list):
                raise PrivateChatsError("OpenClaw 的對話清單看不懂，什麼都沒刪")
            for r in page:
                key = r.get("key") if isinstance(r, dict) else None
                if isinstance(key, str) and key.startswith(f"agent:{agent}:"):
                    found[key] = r
            if len(page) < PAGE:
                break
            offset += PAGE
    return sorted(found.values(), key=lambda r: _used(r) or float("inf"))


def forget(call: Call, agent: str, row: dict, unchanged: bool = False) -> None:
    """Deletes one conversation; the main one is emptied. ``unchanged``: OpenClaw refuses
    when it was used since ``row`` was read."""
    key = row["key"]
    if key == f"agent:{agent}:main":
        call("chat.inject", {"sessionKey": key, "message": CLEARED})
        call("sessions.compact", {"key": key, "maxLines": 1})
        return
    ask = {"key": key, "agentId": agent, "deleteTranscript": True}
    if isinstance(row.get("sessionId"), str):  # not one that was started anew meanwhile
        ask["expectedSessionId"] = row["sessionId"]
        if unchanged and type(row.get("updatedAt")) is int:
            ask["expectedSessionUpdatedAt"] = row["updatedAt"]
    call("sessions.delete", ask)


def old(found: list[dict], agent: str, now: datetime, days: float) -> list[dict]:
    limit = (now - timedelta(days=days)).timestamp() * 1000
    return [r for r in found if (used := _used(r)) is not None and used < limit]


def _empty(row: dict) -> bool:
    return row.get("hasMessages") is False


def expire(call: Call, cfg: SecretaryConfig, now: datetime) -> tuple[int, int]:
    """(how many went, how many could not)."""
    agent, days = _agent(cfg), keep_days(cfg)
    if not days:
        return 0, 0
    gone = failed = 0
    for row in old(rows(call, agent), agent, now, days):
        if _empty(row):
            continue
        try:
            if row["key"] == f"agent:{agent}:main":  # emptying has no such condition
                again = {r["key"]: r for r in rows(call, agent)}.get(row["key"])
                if again is None or _used(again) != _used(row):
                    continue
            forget(call, agent, row, unchanged=True)
            gone += 1
        except GatewayError:  # in use, or changed meanwhile: the next day tries again
            failed += 1
    return gone, failed


def forget_now(call: Call, cfg: SecretaryConfig, key: str = "") -> int:
    """``key``, or every private conversation when it is empty. How many went."""
    agent = _agent(cfg)
    found = [r for r in rows(call, agent) if key in ("", r["key"])]
    if key and not found:
        raise PrivateChatsError("沒有這段私密對話")
    for n, row in enumerate(found):
        try:
            forget(call, agent, row)
        except GatewayError as exc:
            left = len(found) - n
            raise PrivateChatsError(f"刪了 {n} 段，還有 {left} 段沒刪掉（{exc}）") from None
    return len(found)


def _wanted(db: Path) -> set[str]:
    """The packed files that OpenClaw still reads."""
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True, timeout=10)) as con:
        found = con.execute(
            "select archive_name from session_transcript_cold_archives union "
            "select archive_name from session_transcript_cold_archive_chunks"
        )
        return {name for (name,) in found}


def sweep(call: Call, cfg: SecretaryConfig, now: datetime) -> tuple[int, int]:
    """Removes the packed files of private conversations that are gone (see the top).
    (how many are too new to be sure about, how many could not be removed)."""
    agent = _agent(cfg)
    got = call("sessions.list", {"agentId": agent, "archived": False, "limit": 1, "offset": 0})
    db = Path(str(got.get("path") or ""))
    if db.name != "openclaw-agent.sqlite" or db.parts[-4:-1] != ("agents", agent, "agent"):
        raise PrivateChatsError("找不到 OpenClaw 放私密對話的資料夾，不確定壓縮檔有沒有清掉")
    folder = db.parents[1] / "sessions" / "cold"
    new = stuck = 0
    try:
        for f in sorted(folder.iterdir()):
            # Asked again for each file: OpenClaw may take an old one into use again.
            if not PACKED.fullmatch(f.name) or f.is_symlink() or f.name in _wanted(db):
                continue
            try:
                if now.timestamp() - f.stat().st_mtime < NEW_FILE_S:
                    new += 1
                else:
                    f.unlink()
            except OSError:  # held open by another program
                stuck += 1
    except FileNotFoundError:  # nothing was ever packed
        return 0, 0
    except (OSError, sqlite3.Error) as exc:
        raise PrivateChatsError(f"讀不到 OpenClaw 的壓縮檔（{type(exc).__name__}）") from None
    return new, stuck


# --- once a day --------------------------------------------------------------------------


def _file(cfg: SecretaryConfig) -> Path:
    return Path(cfg.state_dir) / FILE


def last(cfg: SecretaryConfig) -> dict:
    """{"at", "ok", "good"}: the last try, and when it last went well."""
    try:
        data = json.loads(_file(cfg).read_text(encoding="utf-8"))
        for key in ("at", "good"):
            if data[key] and datetime.fromisoformat(data[key]).tzinfo is None:
                return {}
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def due(cfg: SecretaryConfig, now: datetime) -> bool:
    if not cfg.private_keep_days:
        return False
    seen, tz = last(cfg), ZoneInfo(cfg.timezone)
    if not seen.get("ok"):
        return True
    return datetime.fromisoformat(seen["at"]).astimezone(tz).date() != now.astimezone(tz).date()


def note(cfg: SecretaryConfig, ok: bool, now: datetime) -> None:
    at = now.isoformat(timespec="seconds")
    data = {"at": at, "ok": ok, "good": at if ok else last(cfg).get("good") or ""}
    # The first try counts from itself, so a Gateway that never answered is told too.
    data["since"] = last(cfg).get("since") or at
    path = _file(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{FILE}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def trouble(cfg: SecretaryConfig, now: datetime) -> str:
    """What to tell the owner, or "". A laptop without OpenClaw for a day is no trouble."""
    if not cfg.private_keep_days:
        return ""
    seen = last(cfg)
    if not seen or seen.get("ok"):
        return ""
    since = datetime.fromisoformat(seen["good"] or seen["since"])
    if now - since < timedelta(days=STALE_DAYS):
        return ""
    return f"超過 {STALE_DAYS} 天沒有清掉過期的私密對話（secretary private expire 看原因）"
