"""Commitments: things the owner or the platform promised, with an optional due time.

Stored as JSON lines (one event per line: add, done, snooze, drop, reopen), so the file
is append-only, merges cleanly in git and keeps history. The chief and the phone panel both
write here, so every write reads, checks and appends under one lock.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench import filelock


@dataclass
class Commitment:
    id: str
    text: str
    owner: str = "me"  # me (the owner) or platform
    due: str = ""  # ISO 8601 with offset, or empty
    source: str = ""
    created: str = ""
    status: str = "open"  # open, done, dropped
    closed: str = ""
    key: str = ""  # of the tap that added it: the same tap twice is one commitment

    def due_at(self) -> datetime | None:
        return datetime.fromisoformat(self.due) if self.due else None


_REL = re.compile(r"^\+(\d+)([mhdw])$")
_UNITS = {"m": "minutes", "h": "hours", "d": "days", "w": "weeks"}
_DAY_WORDS = {"today": 0, "今天": 0, "tomorrow": 1, "明天": 1, "後天": 2}


def parse_when(text: str, now: datetime, tz: ZoneInfo) -> str:
    """Accept ISO, ``+2h``/``+3d``, ``today 18:00``, ``明天 9:00``; return ISO with offset."""
    text = text.strip()
    if not text:
        return ""
    local_now = now.astimezone(tz)
    rel = _REL.match(text)
    if rel:
        delta = timedelta(**{_UNITS[rel.group(2)]: int(rel.group(1))})
        return (local_now + delta).isoformat(timespec="minutes")
    parts = text.split()
    if parts[0] in _DAY_WORDS:
        day = local_now + timedelta(days=_DAY_WORDS[parts[0]])
        hh, mm = (parts[1].split(":") + ["0"])[:2] if len(parts) > 1 else ("18", "0")
        at = day.replace(hour=int(hh), minute=int(mm), second=0, microsecond=0)
        return at.isoformat(timespec="minutes")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        if len(text) == 10:  # date only: end of that working day
            parsed = parsed.replace(hour=18)
        parsed = parsed.replace(tzinfo=tz)
    return parsed.isoformat(timespec="minutes")


class CommitmentStore:
    def __init__(self, path: str | Path, wait_s: float = 10.0) -> None:
        self.path = Path(path)
        self.wait_s = wait_s  # for another writer to finish

    def _events(self) -> list[dict]:
        if not self.path.exists():
            return []
        events = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
        return events

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("ab+") as fh:
            # A line cut short (a crash, an edit by hand) must not swallow the next one.
            if fh.seek(0, 2):
                fh.seek(-1, 2)
                if fh.read(1) != b"\n":
                    fh.write(b"\n")
            fh.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))

    def all(self) -> dict[str, Commitment]:
        items: dict[str, Commitment] = {}
        for ev in self._events():
            op = ev.get("op")
            if op == "add":
                fields = {k: v for k, v in ev.items() if k in Commitment.__dataclass_fields__}
                items[ev["id"]] = Commitment(**fields)
            elif ev.get("id") in items:
                c = items[ev["id"]]
                if op == "done":
                    c.status, c.closed = "done", ev.get("at", "")
                elif op == "drop":
                    c.status, c.closed = "dropped", ev.get("at", "")
                elif op == "reopen":
                    c.status, c.closed = "open", ""
                elif op == "snooze":
                    c.due = ev.get("due", c.due)
        return items

    def open(self) -> list[Commitment]:
        def order(c: Commitment) -> tuple[int, str]:
            return (0 if c.due else 1, c.due or c.created)

        return sorted((c for c in self.all().values() if c.status == "open"), key=order)

    def add(
        self,
        text: str,
        now: datetime,
        due: str = "",
        owner: str = "me",
        source: str = "",
        key: str = "",
    ) -> Commitment:
        with filelock.locked(self.path, self.wait_s):
            return self._add(text, now, due, owner, source, key)

    def _add(
        self, text: str, now: datetime, due: str, owner: str, source: str, key: str
    ) -> Commitment:
        existing = self.all()
        same = next((c for c in existing.values() if key and c.key == key), None)
        if same:
            # Asked again because the answer was lost: the newest words count, once.
            if same.status == "open" and (same.text, same.due) != (text.strip(), due):
                same.text, same.due = text.strip(), due
                self._append({"op": "add", **same.__dict__})
            return same
        base = now.strftime("C%m%d")
        n = 1 + sum(1 for k in existing if k.startswith(base))
        c = Commitment(
            id=f"{base}-{n}",
            text=text.strip(),
            owner=owner,
            due=due,
            source=source,
            created=now.isoformat(timespec="minutes"),
            key=key,
        )
        self._append({"op": "add", **c.__dict__})
        return c

    def _require(self, cid: str) -> Commitment:
        c = self.all().get(cid)
        if c is None:
            raise KeyError(f"沒有這個承諾：{cid}")
        return c

    def _change(self, cid: str, event: dict) -> Commitment:
        with filelock.locked(self.path, self.wait_s):
            self._require(cid)
            self._append({**event, "id": cid})
            return self.all()[cid]

    def done(self, cid: str, now: datetime) -> Commitment:
        return self._change(cid, {"op": "done", "at": now.isoformat(timespec="minutes")})

    def drop(self, cid: str, now: datetime) -> Commitment:
        return self._change(cid, {"op": "drop", "at": now.isoformat(timespec="minutes")})

    def reopen(self, cid: str, now: datetime) -> Commitment:
        return self._change(cid, {"op": "reopen", "at": now.isoformat(timespec="minutes")})

    def snooze(self, cid: str, due: str) -> Commitment:
        return self._change(cid, {"op": "snooze", "due": due})
