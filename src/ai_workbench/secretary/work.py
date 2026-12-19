"""Verification gate: a delegated task is done only on evidence (ADR 0020 step 2, #59).

States, in this order only (docs/proofs/service-team.md, invariants I2 and I4):

    new → running → executed → verified → delivered → accepted
                       ↑           │
                       └─ returned ┘  (a check failed)

- Acceptance checks are fixed while the task is ``new``; they cannot change after work
  starts, and a fingerprint taken at start catches edits to the log itself.
- Nothing sets ``verified`` from a claim. ``verify`` runs every check itself (argv, no
  shell, with a timeout) and records what ran, the exit code and a hash of the output.
- ``accepted`` is the owner's word on delivered work.

Stored as append-only JSON lines under a lock, like commitments and decisions.
"""

from __future__ import annotations

import hashlib
import json
import shlex
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ai_workbench.doctor.system import System
from ai_workbench.secretary.prep import _data, _lines, locked

STATES = ("new", "running", "executed", "verified", "delivered", "accepted")
CHECK_TIMEOUT_S = 600
_SHELL = set(";&|<>`$\n")


class TransitionError(ValueError):
    pass


def parse_check(text: str) -> list[str]:
    """One acceptance check, written like a command line; run without a shell."""
    if not text.strip() or _SHELL & set(text):
        raise ValueError(f"驗收條件要是一個不含 ; & | < > ` $ 的指令：{text!r}")
    return shlex.split(text, posix=True)


def _fingerprint(checks: list[list[str]]) -> str:
    return hashlib.sha256(json.dumps(checks, ensure_ascii=False).encode()).hexdigest()[:16]


@dataclass
class Task:
    id: str
    goal: str
    checks: list[list[str]] = field(default_factory=list)
    state: str = "new"
    executor: str = ""
    locked_checks: str = ""  # fingerprint taken when work started
    where: str = ""  # where the delivered result is
    returns: int = 0
    evidence: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)


class WorkStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def all(self) -> dict[str, Task]:
        tasks: dict[str, Task] = {}
        for line in _lines(self.path):
            try:
                ev = json.loads(line)
                op, tid = ev["op"], ev["id"]
            except (ValueError, KeyError, TypeError):
                continue
            if op == "add":
                if tid not in tasks:
                    t = Task(tid, ev["goal"], [list(c) for c in ev["checks"]])
                    t.history.append({"to": "new", "at": ev["at"]})
                    tasks[tid] = t
                continue
            t = tasks.get(tid)
            if t is None:
                continue
            if op == "check":
                t.checks.append(list(ev["check"]))  # replayed as written; verify compares
            elif op == "move":
                t.state = ev["to"]
                t.history.append({"to": ev["to"], "at": ev["at"]})
                t.executor = ev.get("executor", t.executor)
                t.locked_checks = ev.get("locked_checks", t.locked_checks)
                t.where = ev.get("where", t.where)
            elif op == "evidence":
                t.evidence.append(ev["evidence"])
                if not ev["evidence"]["passed"]:
                    t.returns += 1
        return tasks

    def get(self, tid: str) -> Task:
        t = self.all().get(tid)
        if t is None:
            raise KeyError(f"沒有這個工作：{tid}")
        return t

    def add(self, goal: str, checks: list[list[str]], now: datetime) -> Task:
        goal = _data(goal)
        if not goal or not checks or any(not c for c in checks):
            raise ValueError("一件工作要有目標和至少一個驗收條件")
        with locked(self.path):
            base = now.strftime("W%m%d")
            n = 1 + sum(1 for k in self.all() if k.startswith(base))
            tid = f"{base}-{n}"
            at = now.isoformat(timespec="seconds")
            self._append({"op": "add", "id": tid, "goal": goal, "checks": checks, "at": at})
        return self.get(tid)

    def _move(self, tid: str, frm: tuple[str, ...], to: str, now: datetime, **extra) -> Task:
        with locked(self.path):
            t = self.get(tid)
            if t.state not in frm:
                raise TransitionError(f"{tid} 現在是 {t.state}，不能改成 {to}")
            at = now.isoformat(timespec="seconds")
            self._append({"op": "move", "id": tid, "to": to, "at": at, **extra})
        return self.get(tid)

    def add_check(self, tid: str, check: list[str], now: datetime) -> Task:
        with locked(self.path):
            t = self.get(tid)
            if t.state != "new":
                raise TransitionError(f"{tid} 已經動工，驗收條件不能再改")
            self._append({"op": "check", "id": tid, "check": check})
        return self.get(tid)

    def start(self, tid: str, executor: str, now: datetime) -> Task:
        checks = self.get(tid).checks
        return self._move(
            tid,
            ("new",),
            "running",
            now,
            executor=_data(executor),
            locked_checks=_fingerprint(checks),
        )

    def executed(self, tid: str, now: datetime, note: str = "") -> Task:
        # The worker's note is kept as information only; it never counts as evidence.
        return self._move(tid, ("running",), "executed", now, note=_data(note))

    def deliver(self, tid: str, where: str, now: datetime) -> Task:
        return self._move(tid, ("verified",), "delivered", now, where=_data(where))

    def accept(self, tid: str, now: datetime) -> Task:
        return self._move(tid, ("delivered",), "accepted", now)

    def _record(self, tid: str, evidence: dict, to: str, now: datetime) -> Task:
        with locked(self.path):
            t = self.get(tid)
            if t.state != "executed":
                raise TransitionError(f"{tid} 現在是 {t.state}，不能驗收")
            at = now.isoformat(timespec="seconds")
            self._append({"op": "evidence", "id": tid, "evidence": evidence})
            self._append({"op": "move", "id": tid, "to": to, "at": at})
        return self.get(tid)


def verify(store: WorkStore, tid: str, system: System, now: datetime) -> Task:
    """Run every acceptance check; ``verified`` only if all pass, else back to running."""
    t = store.get(tid)
    if t.state != "executed":
        raise TransitionError(f"{tid} 現在是 {t.state}，不能驗收")
    at = now.isoformat(timespec="seconds")
    if _fingerprint(t.checks) != t.locked_checks:
        evidence = {"at": at, "passed": False, "why": "驗收條件在動工後被改過", "checks": []}
        return store._record(tid, evidence, "running", now)
    results = []
    for argv in t.checks:
        res = system.run(argv, CHECK_TIMEOUT_S)
        output = (res.out or "") + (res.err or "")
        results.append(
            {
                "argv": argv,
                "rc": res.rc,
                "seconds": round(res.elapsed_s, 2),
                "output_sha256": hashlib.sha256(output.encode()).hexdigest()[:16],
                "tail": output[-300:],
            }
        )
    passed = all(r["rc"] == 0 for r in results)
    why = "全部通過" if passed else "有驗收條件沒過"
    evidence = {"at": at, "passed": passed, "why": why, "checks": results}
    return store._record(tid, evidence, "verified" if passed else "running", now)
