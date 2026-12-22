"""Verification gate: a delegated task is done only on evidence (ADR 0020 step 2, #59).

States, in this order only (docs/proofs/service-team.md, invariants I2 and I4):

    new → running → executed → verified → delivered → accepted
                       ↑           │
                       └─ returned ┘  (a check failed)

One reducer, ``apply``, decides every state change, both when a command writes an event
and when the log is read back. Each event names what happened (``start``, ``executed``,
``verification``…); there is no event that sets a state directly.

- Acceptance checks are frozen by ``start``; any later change to them is an integrity
  failure, and a task with an integrity failure stops until the owner looks at it.
- ``verified`` comes only from a ``verification`` event whose results cover exactly the
  frozen checks, for the current attempt, under a claim taken before the checks ran.
  The reducer works out pass or fail from the exit codes; a ``passed`` field is ignored.
- If the task names an output file, verification records its SHA-256 and delivery
  refuses a different place or a file changed since.
- ``accepted`` is the owner's word, recorded by the agent with a pointer to the reply.
- Only ``verify`` claims a task and records results; the store has no public way to.
- Events live in one SQLite table, appended inside ``BEGIN IMMEDIATE`` transactions:
  the check, the reduce and the insert are one atomic step, a crash leaves no half
  line, and the database's own locking replaces lock files. An unreadable or
  unattributable row stops all writes until it is repaired. Keep the file on a local
  disk (SQLite locking is unreliable on network shares).
- Checks run in the working folder recorded when the task was created.

Format: this is the first released format (earlier drafts on this branch were never
installed; the laptop has no work log), so there is nothing to migrate.

Trust boundary (proof assumption A1): the database lives in the owner's data folder.
The rules here catch mistakes, races and crude edits. They do not authenticate events
against someone who can write the file or call this module directly, and the prepared-
work agent can run ``secretary``; stopping a deliberate forger needs process or file-
permission isolation (the restricted prep agent, a follow-up).
Checks are commands the owner (or the head of staff on the owner's behalf) writes
before work starts, and run with the owner's rights: treat them like running the
command yourself.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import ntpath
import os
import posixpath
import re
import shlex
import sqlite3
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextlib import suppress as contextlib_suppress
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ai_workbench.doctor.system import System
from ai_workbench.secretary.prep import LOCK_WAIT_S, _data, locked

STATES = ("new", "running", "executed", "verified", "delivered", "accepted")
CHECK_TIMEOUT_S = 600
TOTAL_BUDGET_S = 1800  # all checks of one verification together
CLAIM_STALE_S = TOTAL_BUDGET_S + 300  # a verifier silent this long is taken over
MAX_CHECKS = 10
MAX_ARGS = 64
_SHELL = set(";&|<>`$")
ID_RE = re.compile(r"W[0-9]{4}-([0-9]{1,6})")  # always fullmatch
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
STATUSES = ("ok", "failed", "timeout", "overtime", "error", "skipped")


class TransitionError(ValueError):
    pass


class _Bad(Exception):
    """An event the reducer refuses."""


# --- checks -----------------------------------------------------------------------------


def validate_argv(argv: object) -> list[str]:
    """One acceptance check as an argv list; the same rule everywhere (review F9)."""
    if not isinstance(argv, list) or not 1 <= len(argv) <= MAX_ARGS:
        raise ValueError(f"驗收條件要是 1–{MAX_ARGS} 個字串組成的指令")
    for arg in argv:
        if not isinstance(arg, str):
            raise ValueError("驗收條件的每一段都要是字串")
        if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in arg) or _SHELL & set(arg):
            raise ValueError("驗收條件不能有控制字元或 ; & | < > ` $")
    if not argv[0].strip():
        raise ValueError("驗收條件要有要執行的程式")
    return list(argv)


def parse_check(text: str) -> list[str]:
    """A check written like a command line (backslashes kept, for Windows paths), or a
    JSON list of strings. Run without a shell."""
    text = text.strip()
    if not text:
        raise ValueError("驗收條件不能是空的")
    if text.startswith("["):
        try:
            return validate_argv(json.loads(text))
        except json.JSONDecodeError as exc:
            raise ValueError("JSON 格式的驗收條件看不懂") from exc
    if _SHELL & set(text) or "\n" in text:
        raise ValueError("驗收條件不能有 ; & | < > ` $ 或換行")
    lex = shlex.shlex(text, posix=True)
    lex.whitespace_split = True
    lex.escape = ""  # C:\Tools\x.exe stays as written; so `a\ b` is two arguments
    lex.commenters = ""
    return validate_argv(list(lex))


def _checks(value: object) -> list[list[str]]:
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_CHECKS:
        raise ValueError(f"一件工作要有 1–{MAX_CHECKS} 個驗收條件")
    return [validate_argv(c) for c in value]


def file_digest(path: str) -> str:
    """SHA-256 of a regular file, or "" when it is missing, not a file, or unreadable."""
    if not os.path.isfile(path):  # never block on a pipe or device
        return ""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for block in iter(lambda: fh.read(1 << 20), b""):
                h.update(block)
    except OSError:
        return ""
    return h.hexdigest()


# --- the reducer ------------------------------------------------------------------------


@dataclass
class Task:
    id: str
    goal: str
    checks: list[list[str]] = field(default_factory=list)
    output: str = ""  # absolute path of the file the work produces, if any
    cwd: str = ""  # working folder the checks run in
    state: str = "new"
    executor: str = ""
    frozen: list[list[str]] = field(default_factory=list)  # checks as of start
    attempt: int = 0  # how many times the worker said it was done
    claim: dict | None = None  # {"run", "attempt", "at"} while a verifier runs
    where: str = ""
    digest: str = ""  # SHA-256 of the output as verified
    returns: int = 0
    accepted_ref: str = ""
    evidence: list[dict] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)  # integrity failures: task frozen


def spec_digest(t: Task) -> str:
    """What start pins: id, goal, checks and output (review N3)."""
    spec = {"id": t.id, "goal": t.goal, "checks": t.checks, "output": t.output, "cwd": t.cwd}
    return hashlib.sha256(json.dumps(spec, ensure_ascii=False).encode()).hexdigest()


def _need(cond: bool, why: str) -> None:
    if not cond:
        raise _Bad(why)


def _int(value: object) -> bool:
    return type(value) is int  # bool is not a count


def _hex(value: object) -> bool:
    return isinstance(value, str) and _HEX64.fullmatch(value) is not None


def _absolute(path: object) -> bool:
    return isinstance(path, str) and (posixpath.isabs(path) or ntpath.isabs(path))


def _aware(text: object) -> bool:
    try:
        return isinstance(text, str) and datetime.fromisoformat(text).tzinfo is not None
    except ValueError:
        return False


def _row_ok(r: object) -> bool:
    """One result row is self-consistent and complete (reviews N5, P9)."""
    if not isinstance(r, dict) or r.get("status") not in STATUSES:
        return False
    rc, status = r.get("rc"), r["status"]
    if status == "skipped":
        return rc is None
    if status == "error":
        return _int(rc) and rc == -3
    rules = {
        "ok": lambda: rc == 0,
        "timeout": lambda: rc == -2,
        "failed": lambda: rc != 0,
        "overtime": lambda: True,  # finished after the total deadline: never a pass
    }
    if not (_int(rc) and rules[status]()):
        return False
    secs = r.get("seconds")
    if type(secs) not in (int, float) or not math.isfinite(secs) or secs < 0:
        return False
    return all(_hex(r.get(k)) for k in ("out_sha256", "err_sha256"))


def _step(tasks: dict[str, Task], ev: dict) -> None:
    """Apply one event or raise _Bad; never half-applies."""
    op, tid, at = ev.get("op"), ev.get("id"), ev.get("at")
    _need(isinstance(tid, str) and isinstance(at, str), "缺少 id 或時間")
    if op == "add":
        _need(bool(ID_RE.fullmatch(tid)), "工作編號格式不對")
        _need(tid not in tasks, f"{tid} 重複建立")
        goal = ev.get("goal")
        _need(isinstance(goal, str) and bool(goal.strip()), "沒有目標")
        try:
            checks = _checks(ev.get("checks"))
        except ValueError as exc:
            raise _Bad(str(exc)) from exc
        output, cwd = ev.get("output", ""), ev.get("cwd", "")
        _need(isinstance(output, str) and _absolute(cwd), "產出或工作資料夾格式不對")
        t = Task(tid, goal, checks, output, cwd)
        t.history.append({"to": "new", "at": at})
        tasks[tid] = t
        return
    t = tasks.get(tid)
    _need(t is not None, f"{tid} 不存在")
    assert t is not None
    _need(not t.problems, "紀錄有問題，等老闆看過")
    if op == "check":
        _need(t.state == "new", "已經動工，驗收條件不能再改")
        try:
            check = validate_argv(ev.get("check"))
        except ValueError as exc:
            raise _Bad(str(exc)) from exc
        _need(len(t.checks) < MAX_CHECKS, f"驗收條件最多 {MAX_CHECKS} 個")
        t.checks.append(check)
    elif op == "start":
        _need(t.state == "new", f"現在是 {t.state}，不能開工")
        _need(ev.get("spec") == spec_digest(t), "工作內容和開工時登記的不一樣")
        t.frozen = copy.deepcopy(t.checks)
        t.executor = str(ev.get("executor", ""))
        t.state = "running"
        t.history.append({"to": "running", "at": at})
    elif op == "executed":
        _need(t.state == "running", f"現在是 {t.state}，不能回報做完")
        attempt = ev.get("attempt")
        _need(_int(attempt) and attempt == t.attempt + 1, "回報次數對不上")
        t.attempt += 1
        t.state = "executed"
        t.history.append({"to": "executed", "at": at, "note": str(ev.get("note", ""))})
    elif op == "claim":
        _need(t.state == "executed", f"現在是 {t.state}，不能驗收")
        attempt = ev.get("attempt")
        ok = _int(attempt) and attempt == t.attempt and isinstance(ev.get("run"), str)
        _need(ok, "登記對不上")
        _need(_aware(at), "時間要帶時區")
        try:
            when = datetime.fromisoformat(at)
            if t.claim is not None:
                held = (when - datetime.fromisoformat(t.claim["at"])).total_seconds()
                _need(held > CLAIM_STALE_S, "正在驗收中")
        except (ValueError, TypeError) as exc:
            raise _Bad("時間格式不對") from exc
        t.claim = {"run": ev["run"], "attempt": t.attempt, "at": at}
    elif op == "renew":
        _need(t.claim is not None and ev.get("run") == t.claim["run"], "沒有這個驗收登記")
        _need(_aware(at), "時間要帶時區")
        t.claim = {**t.claim, "at": at}
    elif op == "release":
        _need(t.claim is not None and ev.get("run") == t.claim["run"], "沒有這個驗收登記")
        t.claim = None
    elif op == "verification":
        _need(t.state == "executed", f"現在是 {t.state}，不能記驗收結果")
        attempt = ev.get("attempt")
        _need(
            t.claim is not None
            and ev.get("run") == t.claim["run"]
            and _int(attempt)
            and attempt == t.attempt
            and bool(ev.get("run")),
            "驗收結果過期或沒有登記",
        )
        _need(_aware(at) and _aware(ev.get("started_at")), "時間要帶時區")
        results = ev.get("results")
        _need(
            isinstance(results, list)
            and len(results) == len(t.frozen) > 0
            and all(_row_ok(r) for r in results)
            and [r.get("argv") for r in results] == t.frozen,
            "驗收結果和動工時定的條件對不上",
        )
        digest = ev.get("digest", "")
        _need(
            digest == "" or (isinstance(digest, str) and bool(_HEX64.match(digest))),
            "產出雜湊格式不對",
        )
        passed = all(r["status"] == "ok" for r in results)
        if t.output and not digest:
            passed = False
        record = {
            "run": ev["run"],
            "attempt": t.attempt,
            "started_at": str(ev.get("started_at", "")),
            "at": at,
            "passed": passed,  # derived here, never read from the event
            "why": str(ev.get("why", "")) if not passed else "全部通過",
            "checks": results,
            "digest": digest,
        }
        t.evidence.append(record)
        t.claim = None
        if passed:
            t.state, t.digest = "verified", digest
        else:
            t.state = "running"
            t.returns += 1
        t.history.append({"to": t.state, "at": at})
    elif op == "reopen":
        _need(t.state == "verified", f"現在是 {t.state}，不能重新打開")
        t.state, t.digest = "running", ""
        t.history.append({"to": "running", "at": at, "why": str(ev.get("why", ""))})
    elif op == "deliver":
        _need(t.state == "verified", f"現在是 {t.state}，不能交付")
        _need(_aware(at), "時間要帶時區")
        where = ev.get("where")
        _need(isinstance(where, str) and bool(where), "沒有交付位置")
        same = where == t.output and ev.get("digest") == t.digest
        _need(not t.output or same, "交付的不是驗收過的檔案")
        _need(bool(t.evidence) and ev.get("run") == t.evidence[-1]["run"], "交付的不是最新那次驗收")
        t.where = where
        t.state = "delivered"
        t.history.append({"to": "delivered", "at": at})
    elif op == "accept":
        _need(t.state == "delivered", f"現在是 {t.state}，不能接受")
        ref = ev.get("ref")
        _need(isinstance(ref, str) and bool(ref.strip()), "沒有記老闆在哪裡說的")
        t.accepted_ref = ref
        t.state = "accepted"
        t.history.append({"to": "accepted", "at": at, "by": "agent-attested"})
    else:
        raise _Bad(f"不認得的紀錄 {op!r}")


def apply(tasks: dict[str, Task], ev: dict, where: str = "") -> str:
    """Replay one event. A refused event freezes its task with the reason; returns a
    problem that belongs to no task ("" when fine)."""
    tid = ev.get("id") if isinstance(ev, dict) else None
    try:
        if not isinstance(ev, dict):
            raise _Bad("不是一筆紀錄")
        _step(tasks, ev)
    except _Bad as exc:
        t = tasks.get(tid) if isinstance(tid, str) else None
        why = f"{where}{exc}"
        if t is None and isinstance(ev, dict) and ev.get("op") == "add" and isinstance(tid, str):
            # a malformed creation still shows up, frozen, so it is not silently lost
            t = tasks[tid] = Task(tid, _data(str(ev.get("goal", ""))) or tid)
        if t is None:
            return why
        if not t.problems:
            t.problems.append(why)
    return ""


# --- the store --------------------------------------------------------------------------


@dataclass
class Snapshot:
    tasks: dict[str, Task]
    broken: int = 0  # rows that are not readable JSON objects
    orphans: list[str] = field(default_factory=list)  # events no task owns
    seen_ids: set[str] = field(default_factory=set)


def _reduce(rows: list[str]) -> Snapshot:
    snap = Snapshot({})
    for n, body in enumerate(rows, 1):
        try:
            ev = json.loads(body)
        except (TypeError, ValueError):
            ev = None
        if not isinstance(ev, dict):
            snap.broken += 1
            continue
        if isinstance(ev.get("id"), str):
            snap.seen_ids.add(ev["id"])
        problem = apply(snap.tasks, ev, f"第 {n} 筆：")
        if problem:
            snap.orphans.append(problem)
    return snap


APP_ID = 0x57424B31  # "WBK1": marks a database as this work log
FORMAT = 1


class WorkStore:
    """Append-only events in SQLite; every write is check + insert in one transaction."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _open(self, create: bool) -> sqlite3.Connection | None:
        """A connection to this work log, or None when reading a log that does not
        exist yet. Refuses (and closes) anything that is not one of ours (Q2, Q3, N2)."""
        if not create and not self.path.exists():
            return None
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path, timeout=LOCK_WAIT_S, isolation_level=None)
        try:
            conn.execute("PRAGMA synchronous=FULL")
            if self._ours(conn):
                return conn
            if create:
                conn.execute("BEGIN IMMEDIATE")
                if (
                    not self._tables(conn)
                    and conn.execute("PRAGMA application_id").fetchone()[0] == 0
                ):
                    conn.execute(f"PRAGMA application_id={APP_ID}")
                    conn.execute(f"PRAGMA user_version={FORMAT}")
                    conn.execute(
                        "CREATE TABLE events ("
                        "seq INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)"
                    )
                conn.execute("COMMIT")
                if self._ours(conn):
                    return conn
            raise ValueError(
                f"{self.path} 不是工作紀錄（舊版 work.jsonl 不再使用；請另指定 work_file）"
            )
        except sqlite3.DatabaseError as exc:
            conn.close()
            raise ValueError(f"{self.path} 不是工作紀錄（{exc}）") from exc
        except BaseException:
            conn.close()
            raise

    @staticmethod
    def _tables(conn: sqlite3.Connection) -> set[str]:
        return {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    @classmethod
    def _ours(cls, conn: sqlite3.Connection) -> bool:
        app = conn.execute("PRAGMA application_id").fetchone()[0]
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        return app == APP_ID and version == FORMAT and "events" in cls._tables(conn)

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._open(create=True)
        assert conn is not None
        try:
            conn.execute("BEGIN IMMEDIATE")  # one writer at a time, readers unaffected
            try:
                yield conn
            except BaseException:
                with contextlib_suppress(sqlite3.Error):  # never hide the original error
                    conn.execute("ROLLBACK")
                raise
            conn.execute("COMMIT")
        finally:
            conn.close()

    @staticmethod
    def _snap(conn: sqlite3.Connection) -> Snapshot:
        return _reduce([r[0] for r in conn.execute("SELECT body FROM events ORDER BY seq")])

    def snapshot(self) -> Snapshot:
        conn = self._open(create=False)
        if conn is None:
            return Snapshot({})
        try:
            return self._snap(conn)
        finally:
            conn.close()

    def all(self) -> dict[str, Task]:
        return self.snapshot().tasks

    def get(self, tid: str) -> Task:
        t = self.all().get(tid)
        if t is None:
            raise KeyError(f"沒有這個工作：{tid}")
        return t

    @staticmethod
    def _task(snap: Snapshot, tid: str) -> Task:
        t = snap.tasks.get(tid)
        if t is None:
            raise KeyError(f"沒有這個工作：{tid}")
        return t

    def _commit(self, conn: sqlite3.Connection, snap: Snapshot, ev: dict) -> Task:
        """Check the event with the reducer, then insert it, inside the open transaction."""
        if snap.broken or snap.orphans:
            raise TransitionError("工作紀錄有讀不懂或對不到工作的資料，先修好再繼續（見晨報）")
        try:
            _step(snap.tasks, ev)
        except _Bad as exc:
            raise TransitionError(f"{ev['id']}：{exc}") from exc
        conn.execute("INSERT INTO events (body) VALUES (?)", (json.dumps(ev, ensure_ascii=False),))
        return snap.tasks[ev["id"]]

    def _write(self, tid: str, make: Callable[[Task], dict]) -> Task:
        with self._tx() as conn:
            snap = self._snap(conn)
            return self._commit(conn, snap, make(self._task(snap, tid)))

    @staticmethod
    def _at(now: datetime) -> str:
        if now.tzinfo is None:
            raise ValueError("時間要帶時區")
        return now.isoformat(timespec="seconds")

    def add(
        self,
        goal: str,
        checks: list[list[str]],
        now: datetime,
        output: str = "",
        cwd: str = "",
    ) -> Task:
        goal = _data(goal)
        if not goal:
            raise ValueError("一件工作要有目標")
        checks = _checks(checks)
        folder = Path(cwd or os.getcwd()).expanduser().resolve()
        if not folder.is_dir():
            raise ValueError(f"工作資料夾不存在：{folder}")
        if output:
            if any(ord(ch) < 0x20 for ch in output):
                raise ValueError("產出路徑不能有控制字元")
            resolved = (folder / Path(output).expanduser()).resolve()
            if resolved.exists() and not resolved.is_file():
                raise ValueError(f"產出要是一個檔案：{resolved}")
            output = str(resolved)  # kept exactly; never passed through _data (P3)
        at = self._at(now)
        with self._tx() as conn:
            snap = self._snap(conn)
            base = now.strftime("W%m%d")
            used = [0]
            for k in snap.seen_ids:  # orphan ids count too, so none is reused
                m = ID_RE.fullmatch(k)
                if m and k.startswith(base + "-"):
                    used.append(int(m.group(1)))
            tid = f"{base}-{max(used) + 1}"
            ev = {"op": "add", "id": tid, "goal": goal, "checks": checks, "cwd": str(folder)}
            if output:
                ev["output"] = output
            ev["at"] = at
            return self._commit(conn, snap, ev)

    def add_check(self, tid: str, check: list[str], now: datetime) -> Task:
        check, at = validate_argv(check), self._at(now)
        return self._write(tid, lambda t: {"op": "check", "id": tid, "check": check, "at": at})

    def start(self, tid: str, executor: str, now: datetime) -> Task:
        at, who = self._at(now), _data(executor)
        return self._write(
            tid,
            lambda t: {"op": "start", "id": tid, "executor": who, "spec": spec_digest(t), "at": at},
        )

    def executed(self, tid: str, now: datetime, note: str = "") -> Task:
        # The worker's note is kept as information only; it never counts as evidence.
        at, note = self._at(now), _data(note)
        return self._write(
            tid,
            lambda t: {
                "op": "executed",
                "id": tid,
                "attempt": t.attempt + 1,
                "at": at,
                "note": note,
            },
        )

    def reopen(self, tid: str, now: datetime, why: str = "") -> Task:
        """Verified work changed before delivery: back to running; evidence is kept."""
        at, why = self._at(now), _data(why)
        return self._write(tid, lambda t: {"op": "reopen", "id": tid, "why": why, "at": at})

    # Internal to verify(): no command reaches these (review N1).
    def _claim(self, tid: str, now: datetime) -> str:
        run, at = uuid.uuid4().hex, self._at(now)
        self._write(
            tid,
            lambda t: {"op": "claim", "id": tid, "run": run, "attempt": t.attempt, "at": at},
        )
        return run

    def _renew(self, tid: str, run: str, now: datetime) -> bool:
        """Keep the claim alive before each check; False once someone else holds it."""
        try:
            self._write(tid, lambda t: {"op": "renew", "id": tid, "run": run, "at": self._at(now)})
        except TransitionError:
            snap = self.snapshot()
            if snap.broken or snap.orphans:
                raise  # a damaged log is reported as such, not as a takeover (Q5)
            return False
        return True

    def _release(self, tid: str, run: str, now: datetime) -> None:
        with contextlib_suppress(TransitionError, KeyError):
            self._write(
                tid, lambda t: {"op": "release", "id": tid, "run": run, "at": self._at(now)}
            )

    def _finish(
        self,
        tid: str,
        run: str,
        results: list[dict],
        now: datetime,
        *,
        digest: str = "",
        why: str = "",
        started_at: str = "",
    ) -> Task:
        """Record one verification, results and outcome in one event (F6)."""
        at = self._at(now)

        def make(t: Task) -> dict:
            attempt = t.claim["attempt"] if t.claim and t.claim["run"] == run else -1
            return {
                "op": "verification",
                "id": tid,
                "run": run,
                "attempt": attempt,
                "started_at": started_at or at,
                "results": results,
                "digest": digest,
                "why": why,
                "at": at,
            }

        return self._write(tid, make)

    def deliver(self, tid: str, where: str, now: datetime) -> Task:
        at = self._at(now)
        t = self.get(tid)
        digest = ""
        if t.output:
            if where and str((Path(t.cwd or ".") / Path(where).expanduser()).resolve()) != t.output:
                raise TransitionError(f"{tid}：交付的位置和驗收的是別的位置（{t.output}）")
            where = t.output
            digest = file_digest(t.output)  # outside the transaction: a slow disk blocks no one
            if t.state == "verified" and digest != t.digest:
                raise TransitionError(f"{tid}：{t.output} 在驗收後被改過，要 reopen 後重新驗收")
        else:
            where = _data(where)
        seen_run = t.evidence[-1]["run"] if t.evidence else ""

        def make(_t: Task) -> dict:
            # bound to the verification this call looked at (P8); the reducer re-checks
            ev = {"op": "deliver", "id": tid, "where": where, "run": seen_run, "at": at}
            if digest:
                ev["digest"] = digest
            return ev

        return self._write(tid, make)

    def accept(self, tid: str, now: datetime, ref: str = "") -> Task:
        """The owner said yes. ``ref`` points to the owner's reply (agent-attested)."""
        ref, at = _data(ref), self._at(now)
        if not ref:
            raise ValueError("接受要記老闆在哪裡說的（--ref）")
        return self._write(tid, lambda t: {"op": "accept", "id": tid, "ref": ref, "at": at})


def _run_one(system: System, argv: list[str], timeout_s: float, cwd: str) -> dict:
    try:
        res = system.run(argv, timeout_s, cwd=cwd or None)
    except Exception as exc:  # noqa: BLE001 - a runner error is a failed check, never a pass
        return {"argv": argv, "rc": -3, "status": "error", "tail": type(exc).__name__}
    out, err = res.out or "", res.err or ""
    rc = res.rc if type(res.rc) is int else -3
    if rc == 0:
        status = "ok"
    elif rc == -2:
        status = "timeout"
    elif rc == -3:
        status = "error"
    else:
        status = "failed"
    return {
        "argv": argv,
        "rc": rc,
        "status": status,
        "seconds": round(res.elapsed_s, 2),
        "out_sha256": hashlib.sha256(out.encode()).hexdigest(),
        "err_sha256": hashlib.sha256(err.encode()).hexdigest(),
        "tail": (err or out)[-300:],
    }


def verify(
    store: WorkStore,
    tid: str,
    system: System,
    now: datetime,
    clock: Callable[[], float] = time.monotonic,
) -> Task:
    """Claim, run every frozen check (argv, no shell, one monotonic time budget), hash
    the output file before and after, and record it all as one event. Raises
    TransitionError when the task is not ready, being verified, taken over, or broken."""
    started = WorkStore._at(now)  # also refuses a naive time
    # One verifier per task for the whole run, however long a check hangs or the laptop
    # sleeps; the OS drops the lock if this process dies (N4).
    gate = store.path.with_name(f"{store.path.name}.{tid}.verify")
    try:
        with locked(gate, wait_s=0):
            return _verify_locked(store, tid, system, now, clock, started)
    except TimeoutError:
        raise TransitionError(f"{tid}：正在驗收中") from None


def _verify_locked(
    store: WorkStore,
    tid: str,
    system: System,
    now: datetime,
    clock: Callable[[], float],
    started: str,
) -> Task:
    def wall() -> datetime:
        return max(system.now().astimezone(now.tzinfo), now)

    run = store._claim(tid, now)
    try:
        t = store.get(tid)
        before = file_digest(t.output) if t.output else ""
        deadline = clock() + TOTAL_BUDGET_S
        results = []
        for argv in t.frozen:
            # renewing keeps the claim fresh and stops this verifier before its next
            # command if the claim was taken over (N4)
            if not store._renew(tid, run, wall()):
                raise TransitionError(f"{tid}：驗收登記已被接手，這次驗收不算")
            left = deadline - clock()
            if left <= 0:
                results.append({"argv": argv, "rc": None, "status": "skipped", "tail": "沒時間了"})
                continue
            row = _run_one(system, argv, min(CHECK_TIMEOUT_S, left), t.cwd)
            if row["status"] == "ok" and clock() > deadline:
                row["status"] = "overtime"  # finished past the total budget (P9)
            results.append(row)
        after = file_digest(t.output) if t.output else ""
        digest = after if before == after else ""
        if t.output and not before:
            why = f"找不到產出 {t.output}"
        elif t.output and before != after:
            why = "驗收中產出檔被換過"
        elif all(r["status"] == "ok" for r in results):
            why = ""
        else:
            bad = [r for r in results if r["status"] != "ok"]
            why = f"{len(bad)} 項驗收沒過"
        return store._finish(tid, run, results, wall(), digest=digest, why=why, started_at=started)
    except BaseException:
        try:
            when = wall()
        except Exception:  # noqa: BLE001 - a broken clock must not keep the claim (Q5)
            when = now
        with contextlib_suppress(Exception):
            store._release(tid, run, when)  # no-op when the claim is no longer ours (P5)
        raise
