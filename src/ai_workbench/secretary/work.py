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
- A line in the middle of the log that cannot be read stops all writes until it is
  repaired; a line cut off at the very end (a crash mid-write) is marked and tolerated.

Log format: this is the first released format (the earlier draft on this branch was
never installed), so there is nothing to migrate.

Trust boundary (proof assumption A1): the log lives in the owner's data folder and
specialists have no write access to it. The checks above catch mistakes, races and
crude edits; they do not authenticate events against someone who can write the file.
Checks are commands the owner (or the head of staff on the owner's behalf) writes
before work starts, and run with the owner's rights: treat them like running the
command yourself.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shlex
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from ai_workbench.doctor.system import System
from ai_workbench.secretary.prep import _data, locked

STATES = ("new", "running", "executed", "verified", "delivered", "accepted")
CHECK_TIMEOUT_S = 600
TOTAL_BUDGET_S = 1800  # all checks of one verification together
CLAIM_STALE_S = TOTAL_BUDGET_S + 300  # a verifier silent this long is taken over
MAX_CHECKS = 10
MAX_ARGS = 64
_SHELL = set(";&|<>`$")
ID_RE = re.compile(r"^W[0-9]{4}-([0-9]{1,6})$")
_HEX64 = re.compile(r"^[0-9a-f]{64}$")
STATUSES = ("ok", "failed", "timeout", "error", "skipped")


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
    spec = {"id": t.id, "goal": t.goal, "checks": t.checks, "output": t.output}
    return hashlib.sha256(json.dumps(spec, ensure_ascii=False).encode()).hexdigest()


def _need(cond: bool, why: str) -> None:
    if not cond:
        raise _Bad(why)


def _int(value: object) -> bool:
    return type(value) is int  # bool is not a count


def _row_ok(r: object) -> bool:
    """One result row is self-consistent (review N5)."""
    if not isinstance(r, dict) or r.get("status") not in STATUSES:
        return False
    rc, status = r.get("rc"), r["status"]
    if status == "skipped":
        good = rc is None
    elif status == "ok":
        good = _int(rc) and rc == 0
    elif status == "timeout":
        good = _int(rc) and rc == -2
    elif status == "error":
        good = _int(rc) and rc == -3
    else:
        good = _int(rc) and rc != 0
    for key in ("out_sha256", "err_sha256"):
        if key in r and not (isinstance(r[key], str) and _HEX64.match(r[key])):
            good = False
    return good


def _step(tasks: dict[str, Task], ev: dict) -> None:
    """Apply one event or raise _Bad; never half-applies."""
    op, tid, at = ev.get("op"), ev.get("id"), ev.get("at")
    _need(isinstance(tid, str) and isinstance(at, str), "缺少 id 或時間")
    if op == "add":
        _need(bool(ID_RE.match(tid)), "工作編號格式不對")
        _need(tid not in tasks, f"{tid} 重複建立")
        goal = ev.get("goal")
        _need(isinstance(goal, str) and bool(goal.strip()), "沒有目標")
        try:
            checks = _checks(ev.get("checks"))
        except ValueError as exc:
            raise _Bad(str(exc)) from exc
        output = ev.get("output", "")
        _need(isinstance(output, str), "產出位置格式不對")
        t = Task(tid, goal, checks, output)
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
        try:
            when = datetime.fromisoformat(at)
            if t.claim is not None:
                held = (when - datetime.fromisoformat(t.claim["at"])).total_seconds()
                _need(held > CLAIM_STALE_S, "正在驗收中")
        except (ValueError, TypeError) as exc:
            raise _Bad("時間格式不對") from exc
        t.claim = {"run": ev["run"], "attempt": t.attempt, "at": at}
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
            and attempt == t.attempt,
            "驗收結果過期或沒有登記",
        )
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
        where = ev.get("where")
        _need(isinstance(where, str) and bool(where), "沒有交付位置")
        same = where == t.output and ev.get("digest") == t.digest
        _need(not t.output or same, "交付的不是驗收過的檔案")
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

TORN = "torn"  # marker written after a line cut off by a crash


class WorkStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.broken_lines = 0
        self.interior_broken = 0  # unreadable lines with good lines after them
        self.orphans: list[str] = []
        self.seen_ids: set[str] = set()

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lead = ""
        if self.path.exists() and self.path.stat().st_size:
            with self.path.open("rb") as fh:
                fh.seek(-1, 2)
                if fh.read(1) != b"\n":  # isolate and mark a torn last line
                    lead = "\n" + json.dumps({"op": TORN, "at": event.get("at", "")}) + "\n"
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(lead + json.dumps(event, ensure_ascii=False) + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def _events(self) -> list[tuple[dict | None, bool]]:
        """(event or None when unreadable, whether the line ended with a newline)."""
        if not self.path.exists():
            return []
        data = self.path.read_bytes()
        out: list[tuple[dict | None, bool]] = []
        parts = data.split(b"\n")
        for i, raw in enumerate(parts):
            if not raw.strip():
                continue
            ended = i < len(parts) - 1
            try:
                ev = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                out.append((None, ended))
                continue
            out.append((ev if isinstance(ev, dict) else None, ended))
        return out

    def all(self) -> dict[str, Task]:
        tasks: dict[str, Task] = {}
        self.broken_lines, self.interior_broken, self.orphans = 0, 0, []
        self.seen_ids = set()
        events = self._events()
        for n, (ev, ended) in enumerate(events, 1):
            if ev is None:
                self.broken_lines += 1
                after = events[n][0] if n < len(events) else None
                # Only a line cut off without its newline is a crash at the end; it is
                # followed by nothing or by the marker _append writes. Anything else is
                # corruption, and a skipped event could hide a check (review N9).
                torn = not ended or (isinstance(after, dict) and after.get("op") == TORN)
                if not torn:
                    self.interior_broken += 1
                continue
            if ev.get("op") == TORN:
                continue
            if isinstance(ev.get("id"), str):
                self.seen_ids.add(ev["id"])
            problem = apply(tasks, ev, f"第 {n} 筆：")
            if problem:
                self.orphans.append(problem)
        return tasks

    def get(self, tid: str) -> Task:
        t = self.all().get(tid)
        if t is None:
            raise KeyError(f"沒有這個工作：{tid}")
        return t

    def _commit(self, ev: dict) -> Task:
        """Check the event with the reducer, then write it. Call with the lock held."""
        tasks = self.all()
        if self.interior_broken:
            raise TransitionError("工作紀錄中間有壞掉的行，先修好再繼續（見晨報）")
        try:
            _step(tasks, ev)
        except _Bad as exc:
            raise TransitionError(f"{ev['id']}：{exc}") from exc
        self._append(ev)
        return tasks[ev["id"]]

    @staticmethod
    def _at(now: datetime) -> str:
        if now.tzinfo is None:
            raise ValueError("時間要帶時區")
        return now.isoformat(timespec="seconds")

    def add(self, goal: str, checks: list[list[str]], now: datetime, output: str = "") -> Task:
        goal = _data(goal)
        if not goal:
            raise ValueError("一件工作要有目標")
        checks = _checks(checks)
        if output:
            resolved = Path(output).expanduser().resolve()
            if resolved.exists() and not resolved.is_file():
                raise ValueError(f"產出要是一個檔案：{resolved}")
            output = str(resolved)
        with locked(self.path):
            base = now.strftime("W%m%d")
            self.all()
            used = [0]
            for k in self.seen_ids:  # orphan ids count too, so none is reused
                m = ID_RE.match(k)
                if m and k.startswith(base + "-"):
                    used.append(int(m.group(1)))
            tid = f"{base}-{max(used) + 1}"
            ev = {"op": "add", "id": tid, "goal": goal, "checks": checks, "at": self._at(now)}
            if output:
                ev["output"] = output
            return self._commit(ev)

    def add_check(self, tid: str, check: list[str], now: datetime) -> Task:
        check = validate_argv(check)
        with locked(self.path):
            return self._commit({"op": "check", "id": tid, "check": check, "at": self._at(now)})

    def start(self, tid: str, executor: str, now: datetime) -> Task:
        with locked(self.path):  # spec read, pinned and written under one lock (F7)
            t = self.get(tid)
            ev = {
                "op": "start",
                "id": tid,
                "executor": _data(executor),
                "spec": spec_digest(t),
                "at": self._at(now),
            }
            return self._commit(ev)

    def executed(self, tid: str, now: datetime, note: str = "") -> Task:
        # The worker's note is kept as information only; it never counts as evidence.
        with locked(self.path):
            t = self.get(tid)
            ev = {"op": "executed", "id": tid, "attempt": t.attempt + 1, "at": self._at(now)}
            ev["note"] = _data(note)
            return self._commit(ev)

    def reopen(self, tid: str, now: datetime, why: str = "") -> Task:
        """Verified work changed before delivery: back to running; evidence is kept."""
        with locked(self.path):
            return self._commit({"op": "reopen", "id": tid, "why": _data(why), "at": self._at(now)})

    # Internal to verify(): no command reaches these (review N1).
    def _claim(self, tid: str, now: datetime) -> str:
        with locked(self.path):
            run = uuid.uuid4().hex
            t = self.get(tid)
            ev = {"op": "claim", "id": tid, "run": run, "attempt": t.attempt, "at": self._at(now)}
            self._commit(ev)
        return run

    def _holds(self, tid: str, run: str) -> bool:
        t = self.all().get(tid)
        return t is not None and t.claim is not None and t.claim["run"] == run

    def _release(self, tid: str, run: str, now: datetime) -> None:
        with locked(self.path):
            if self._holds(tid, run):
                self._commit({"op": "release", "id": tid, "run": run, "at": self._at(now)})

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
        with locked(self.path):
            t = self.get(tid)
            attempt = t.claim["attempt"] if t.claim and t.claim["run"] == run else -1
            ev = {
                "op": "verification",
                "id": tid,
                "run": run,
                "attempt": attempt,
                "started_at": started_at,
                "results": results,
                "digest": digest,
                "why": why,
                "at": self._at(now),
            }
            return self._commit(ev)

    def deliver(self, tid: str, where: str, now: datetime) -> Task:
        t = self.get(tid)
        digest = ""
        if t.output:
            if where and str(Path(where).expanduser().resolve()) != t.output:
                raise TransitionError(f"{tid}：交付的位置和驗收的是別的位置（{t.output}）")
            where = t.output
            digest = file_digest(t.output)  # outside the lock: a slow disk blocks no one
            if t.state == "verified" and digest != t.digest:
                raise TransitionError(f"{tid}：{t.output} 在驗收後被改過，要 reopen 後重新驗收")
        with locked(self.path):  # the reducer re-checks state and digest under the lock
            ev = {"op": "deliver", "id": tid, "where": _data(where), "at": self._at(now)}
            if digest:
                ev["digest"] = digest
            return self._commit(ev)

    def accept(self, tid: str, now: datetime, ref: str = "") -> Task:
        """The owner said yes. ``ref`` points to the owner's reply (agent-attested)."""
        ref = _data(ref)
        if not ref:
            raise ValueError("接受要記老闆在哪裡說的（--ref）")
        with locked(self.path):
            ev = {"op": "accept", "id": tid, "ref": ref, "at": self._at(now)}
            return self._commit(ev)


def _run_one(system: System, argv: list[str], timeout_s: float) -> dict:
    try:
        res = system.run(argv, timeout_s)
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
    run = store._claim(tid, now)
    try:
        t = store.get(tid)
        before = file_digest(t.output) if t.output else ""
        deadline = clock() + TOTAL_BUDGET_S
        results = []
        for argv in t.frozen:
            if not store._holds(tid, run):
                raise TransitionError(f"{tid}：驗收登記已被接手，這次驗收不算")
            left = deadline - clock()
            if left <= 0:
                results.append({"argv": argv, "rc": None, "status": "skipped", "tail": "沒時間了"})
                continue
            results.append(_run_one(system, argv, min(CHECK_TIMEOUT_S, left)))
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
        done = system.now().astimezone(now.tzinfo)
        return store._finish(
            tid, run, results, max(done, now), digest=digest, why=why, started_at=started
        )
    except TransitionError:
        raise  # lost or stale claim: not ours to release
    except BaseException:
        store._release(tid, run, now)
        raise
