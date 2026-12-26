"""Commitments: things the owner or the platform promised, with an optional due time.

Stored as JSON lines (one event per line: add, done, snooze, drop, reopen, page, move, and
space, close for the spaces), so the file is append-only, merges cleanly in git and keeps
history. The chief and the phone panel both write here, so every write reads, checks and
appends under one lock.

Each one is a card with a short page: what was decided, where it stands, what comes next and
whose turn it is. A conversation about it starts from that page instead of from everything
that was ever said (ADR 0027). A space (a project) holds cards; without one they are everyday.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench import filelock

MAX_LINE = 200  # characters in one line of a page
MAX_TITLE = 300
MAX_DECIDED = 8  # the newest ones are on the page, the file keeps them all
MAX_NAME = 30
MAX_THINGS = 20  # on the page of a project
OPS = ("add", "done", "drop", "snooze", "reopen", "page", "move", "space", "close")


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
    space: str = ""  # the project it belongs to, or empty for everyday
    decided: list[str] = field(default_factory=list)  # "MM-DD what", oldest first
    now: str = ""  # where it stands
    next: str = ""  # what comes next
    turn: str = ""  # whose turn it is: me, platform, or empty when nobody said

    def due_at(self) -> datetime | None:
        return datetime.fromisoformat(self.due) if self.due else None


@dataclass
class Space:
    id: str
    name: str
    status: str = "open"  # open, closed


def one_line(text: str, most: int = MAX_LINE) -> str:
    """A page is short lines: breaks become spaces, and what is too long is refused."""
    text = " ".join(text.split())
    if len(text) > most:
        raise ValueError(f"最多 {most} 個字，這句有 {len(text)} 個")
    return text


def page(c: Commitment, space: str = "") -> str:
    """The card as the chief reads it at the start of a conversation about it."""
    who = {"me": "老闆", "platform": "你和團隊"}
    lines = [f"這段對話只談這件事（{c.id}）：{_cut(c.text, MAX_TITLE)}"]
    if space:
        lines.append(f"專案：{space}")
    if c.due:
        lines.append(f"期限：{c.due}")
    if c.status != "open":
        lines.append("狀態：" + ("已完成" if c.status == "done" else "不做了"))
    if c.decided:
        lines += ["已決定：", *(f"- {d}" for d in c.decided[-MAX_DECIDED:])]
    if c.now:
        lines.append(f"目前：{c.now}")
    if c.next:
        lines.append(f"下一步：{c.next}")
    if c.turn:
        lines.append(f"輪到：{who[c.turn]}")
    return "\n".join(lines)


def _cut(text: str, most: int) -> str:
    """In one line of at most ``most``: the chief may have written it down at any length."""
    text = " ".join(text.split())
    return text if len(text) <= most else text[: most - 1] + "…"


def space_page(s: Space, items: list[Commitment]) -> str:
    """A project's own conversation starts from what is open in it."""
    lines = [f"這段對話談這個專案（{s.id}）：{s.name}"]
    mine = [c for c in items if c.space == s.id and c.status == "open"]
    if mine:
        lines.append("清單上的事，各有自己的對話：")
        lines += [
            f"- {c.id} {_cut(c.text, 60)}" + (f"。目前：{_cut(c.now, 60)}" if c.now else "")
            for c in mine[-MAX_THINGS:]
        ]
        if len(mine) > MAX_THINGS:
            lines.append(f"（更早的還有 {len(mine) - MAX_THINGS} 件）")
    return "\n".join(lines)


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

    def read(self) -> tuple[dict[str, Commitment], dict[str, Space]]:
        """Both as of one moment, never while another writer is in the middle of a line."""
        with filelock.locked(self.path, self.wait_s):
            return self.all(), self.spaces()

    def spaces(self) -> dict[str, Space]:
        found: dict[str, Space] = {}
        for ev in self._events():
            if ev.get("op") == "space":  # the same id again is a new name
                found[ev["id"]] = Space(ev["id"], ev["name"])
            elif ev.get("op") == "close" and ev.get("id") in found:
                found[ev["id"]].status = "closed"
        return found

    def open_space(self, name: str) -> Space:
        """The same name twice is one space; a closed one is opened again."""
        name = one_line(name, MAX_NAME)
        if not name:
            raise ValueError("專案要有名字")
        with filelock.locked(self.path, self.wait_s):
            there = self.spaces()
            same = [s for s in there.values() if s.name == name]
            if same and same[0].status == "open":
                return same[0]
            sid = same[0].id if same else f"S{len(there) + 1}"
            self._append({"op": "space", "id": sid, "name": name})
            return Space(sid, name)

    def rename_space(self, sid: str, name: str) -> Space:
        name = one_line(name, MAX_NAME)
        with filelock.locked(self.path, self.wait_s):
            self._space(sid)
            if not name or any(s.name == name and s.id != sid for s in self.spaces().values()):
                raise ValueError("這個名字是空的，或已經有別的專案用了")
            self._append({"op": "space", "id": sid, "name": name})
            return Space(sid, name)

    def close_space(self, sid: str) -> Space:
        """Its cards stay in it, and are still on the list."""
        with filelock.locked(self.path, self.wait_s):
            space = self._space(sid)
            self._append({"op": "close", "id": sid})
            return Space(sid, space.name, "closed")

    def _space(self, sid: str) -> Space:
        space = self.spaces().get(sid)
        if space is None or space.status != "open":
            raise KeyError(f"沒有這個專案：{sid}")
        return space

    def all(self) -> dict[str, Commitment]:
        items: dict[str, Commitment] = {}
        for ev in self._events():
            op = ev.get("op")
            if op == "add":
                fields = {k: v for k, v in ev.items() if k in Commitment.__dataclass_fields__}
                items[ev["id"]] = Commitment(**fields)
                items[ev["id"]].decided = list(items[ev["id"]].decided)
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
                elif op == "move":
                    c.space = ev.get("space", "")
                elif op == "page":
                    c.text = ev.get("text", c.text)
                    c.now = ev.get("now", c.now)
                    c.next = ev.get("next", c.next)
                    c.turn = ev.get("turn", c.turn)
                    c.decided += ev.get("decided", [])
        return items

    def story(self, cid: str) -> list[dict]:
        """What happened to it, oldest first: each time it stood somewhere new, and each
        decision. The page has only the last of these; the file kept them all."""
        out = []
        for ev in self._events():
            if ev.get("id") != cid:
                continue
            at, op = ev.get("at", ""), ev.get("op")
            if op == "add":
                out.append({"at": ev.get("created", ""), "kind": "new", "text": ""})
            elif op == "page":
                out += [
                    {"at": at, "kind": "decided", "text": d.partition(" ")[2] or d}
                    for d in ev.get("decided", [])
                ]
                if ev.get("now"):
                    out.append({"at": at, "kind": "now", "text": ev["now"]})
            elif op in ("done", "drop", "reopen"):
                out.append({"at": at, "kind": op, "text": ""})
        return out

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
        space: str = "",
    ) -> Commitment:
        with filelock.locked(self.path, self.wait_s):
            return self._add(text, now, due, owner, source, key, space)

    def _add(
        self, text: str, now: datetime, due: str, owner: str, source: str, key: str, space: str
    ) -> Commitment:
        existing = self.all()
        if key and (same := [c for c in existing.values() if c.key == key]):
            return same[0]
        if space:
            self._space(space)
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
            space=space,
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

    def move(self, cid: str, space: str) -> Commitment:
        """Into a space, or back to everyday with an empty one."""
        with filelock.locked(self.path, self.wait_s):
            self._require(cid)
            if space:
                self._space(space)
            self._append({"op": "move", "id": cid, "space": space})
            return self.all()[cid]

    def write_page(
        self,
        cid: str,
        now: datetime,
        *,
        text: str | None = None,
        stands: str | None = None,
        next: str | None = None,  # noqa: A002
        turn: str | None = None,
        decided: str = "",
        ref: str = "",
    ) -> Commitment:
        """Change what is given and leave the rest. The same decision twice is one line.
        ``ref`` is the question it answers: written once, whatever its words are."""
        if turn not in (None, "", "me", "platform"):
            raise ValueError("輪到誰只能是 me 或 platform")
        event: dict = {
            k: one_line(v)
            for k, v in {"text": text, "now": stands, "next": next, "turn": turn}.items()
            if v is not None
        }
        if event.get("text") == "":
            raise ValueError("這件事要有名字")
        decided = one_line(decided)
        with filelock.locked(self.path, self.wait_s):
            c = self._require(cid)
            if ref:
                new = all(e.get("id") != cid or e.get("ref") != ref for e in self._events())
            else:
                new = decided not in (d.partition(" ")[2] for d in c.decided[-1:])
            if decided and new:
                event["decided"] = [f"{now:%m-%d} {decided}"]
                if ref:
                    event["ref"] = ref
            if event:
                at = now.isoformat(timespec="minutes")
                self._append({"op": "page", "id": cid, "at": at, **event})
            return self.all()[cid]
