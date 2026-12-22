"""Verification gate (ADR 0020 build step 2; proof invariants I2 and I4, issue #59).

A task is "verified" only when the gate itself ran the acceptance checks that were fixed
before the work started and every one passed. Nothing a worker says moves it there.
"""

import contextlib
import json
import random
import sqlite3
import threading
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.doctor.system import CmdResult
from ai_workbench.secretary import work
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.sources import collect

NOW = datetime(2026, 12, 21, 2, 0, tzinfo=UTC)


class FakeSystem:
    def __init__(self, results=None):
        self.t = NOW
        self.results = results or {}  # first argv word -> rc
        self.calls = []

    def now(self):
        return self.t

    def run(self, cmd, timeout_s, cwd=None):
        self.calls.append(cmd)
        return CmdResult(self.results.get(cmd[0], 0), out="ok\n", elapsed_s=0.1)


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "c.jsonl"),
        decisions_file=str(tmp_path / "d.jsonl"),
        work_file=str(tmp_path / "work.sqlite3"),
        quota_ledger=str(tmp_path / "ledger" / "quota-daily.csv"),
        github_enabled=False,
        prep_enabled=True,
    )


def _store(cfg):
    return work.WorkStore(cfg.work_file)


def test_the_happy_path_needs_every_state_in_order(cfg):
    store, sys = _store(cfg), FakeSystem()
    t = store.add("改履歷", [["pytest", "-q"]], NOW)
    assert t.state == "new"
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW, note="草稿在 drafts/cv.md")
    t = work.verify(store, t.id, sys, NOW)
    assert t.state == "verified" and t.evidence[-1]["passed"] is True
    store.deliver(t.id, "drafts/cv.md", NOW)
    t = store.accept(t.id, NOW, ref="聊天：可以")
    assert t.state == "accepted"
    assert [e["to"] for e in t.history] == [
        "new",
        "running",
        "executed",
        "verified",
        "delivered",
        "accepted",
    ]


def test_a_failing_check_sends_the_work_back(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest", "-q"], ["lint"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    t = work.verify(store, t.id, FakeSystem({"lint": 1}), NOW)
    assert t.state == "running" and t.evidence[-1]["passed"] is False
    assert t.returns == 1


@pytest.mark.parametrize(
    "step",
    ["executed", "deliver", "accept", "verify"],
)
def test_no_state_can_be_skipped(cfg, step):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    with pytest.raises(work.TransitionError):
        if step == "executed":
            store.executed(t.id, NOW)
        elif step == "deliver":
            store.deliver(t.id, "x", NOW)
        elif step == "accept":
            store.accept(t.id, NOW, ref="x")
        else:
            work.verify(store, t.id, FakeSystem(), NOW)


def test_there_is_no_way_to_mark_verified_except_running_the_checks(cfg):
    """I2: no store method or command sets "verified" from a claim."""
    public = {n for n in dir(work.WorkStore) if not n.startswith("_")}
    assert "verified" not in public and "set_state" not in public
    with pytest.raises(SystemExit):  # and no command for it either
        run(["work", "verified", "W1221-1"], FakeSystem(), cfg)


def test_checks_cannot_change_after_work_starts(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    store.add_check(t.id, ["lint"], NOW)  # still new: allowed
    store.start(t.id, "codex", NOW)
    with pytest.raises(work.TransitionError):
        store.add_check(t.id, ["true"], NOW)
    assert store.get(t.id).checks == [["pytest"], ["lint"]]


def test_a_task_needs_at_least_one_check(cfg):
    with pytest.raises(ValueError):
        _store(cfg).add("沒有驗收條件", [], NOW)


def test_tampered_checks_in_the_log_fail_verification(cfg):
    """A check appended after start is an integrity failure, never a pass (review F1/F2)."""
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    _forge(cfg, op="check", id=t.id, check=["true"], at="x")  # a worker edits the log
    with pytest.raises(work.TransitionError, match="紀錄有問題"):
        work.verify(store, t.id, FakeSystem(), NOW)
    t = store.get(t.id)
    assert t.state == "executed" and t.problems


def test_a_missing_or_timed_out_command_is_a_failure(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["nope"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    t = work.verify(store, t.id, FakeSystem({"nope": -1}), NOW)
    assert t.state == "running"


def test_evidence_records_what_ran_not_what_was_claimed(cfg):
    store, sys = _store(cfg), FakeSystem()
    t = store.add("改履歷", [["pytest", "-q"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW, note="我都測過了，全部通過")
    t = work.verify(store, t.id, sys, NOW)
    ev = t.evidence[-1]
    assert sys.calls == [["pytest", "-q"]]
    assert ev["checks"][0]["argv"] == ["pytest", "-q"] and ev["checks"][0]["rc"] == 0


def test_delivered_work_waits_for_the_owner_in_the_brief(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    work.verify(store, t.id, FakeSystem(), NOW)
    store.deliver(t.id, "drafts/cv.md", NOW)
    items = [i for i in collect(FakeSystem(), cfg, NOW) if i.source == "work"]
    assert len(items) == 1 and "drafts/cv.md" in items[0].detail
    store.accept(t.id, NOW, ref="x")
    assert [i for i in collect(FakeSystem(), cfg, NOW) if i.source == "work"] == []


def test_returned_too_often_is_named_in_the_brief(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["lint"]], NOW)
    store.start(t.id, "codex", NOW)
    for _ in range(3):
        store.executed(t.id, NOW)
        work.verify(store, t.id, FakeSystem({"lint": 1}), NOW)
    items = [i for i in collect(FakeSystem(), cfg, NOW) if i.source == "work"]
    assert any("退回 3 次" in i.title for i in items)


def test_cli_round_trip(cfg):
    sys = FakeSystem()
    code, out = run(["work", "add", "改履歷", "--check", "pytest -q"], sys, cfg)
    assert code == 0 and "W1221-1" in out
    assert run(["work", "start", "W1221-1", "--executor", "codex"], sys, cfg)[0] == 0
    assert run(["work", "verify", "W1221-1"], sys, cfg)[0] == 1  # not executed yet
    assert run(["work", "executed", "W1221-1"], sys, cfg)[0] == 0
    code, out = run(["work", "verify", "W1221-1"], sys, cfg)
    assert code == 0 and "通過" in out
    assert run(["work", "deliver", "W1221-1", "--where", "drafts/cv.md"], sys, cfg)[0] == 0
    assert "delivered" in run(["work", "list"], sys, cfg)[1]
    assert sys.calls[-1] == ["pytest", "-q"]


def test_check_text_is_split_without_a_shell(cfg):
    assert work.parse_check('python -m pytest "tests/a b.py"') == [
        "python",
        "-m",
        "pytest",
        "tests/a b.py",
    ]
    with pytest.raises(ValueError):
        work.parse_check("pytest; rm -rf /")
    with pytest.raises(ValueError):
        work.parse_check("")


def test_history_survives_a_new_process(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    store.start(t.id, "codex", NOW + timedelta(minutes=1))
    again = work.WorkStore(cfg.work_file).get(t.id)
    assert again.state == "running" and again.executor == "codex"


@pytest.mark.parametrize("prep_on", [True, False])
def test_standing_orders_say_done_means_verified(cfg, prep_on):
    """The work rules do not depend on prepared work, which is off by default (#50)."""
    from ai_workbench.secretary import orders

    cfg.prep_enabled = prep_on
    text = orders.render(cfg)
    assert "secretary work add" in text and "secretary work verify" in text
    assert "沒有通過 verify 不能說完成" in text
    assert "secretary work deliver" in text and "secretary work accept" in text
    assert text.count("### 交辦的工作要有證據") == 1
    assert ("decide answer" in text) is prep_on


# --- GPT review of #101 (F1–F15) ---------------------------------------------


def _row(argv, rc, status):
    return {"argv": argv, "rc": rc, "status": status, "seconds": 0.1,
            "out_sha256": "0" * 64, "err_sha256": "0" * 64}  # fmt: skip


def _raw(cfg, body):
    """Write a row straight into the database, as a forger with file access could."""
    work.WorkStore(cfg.work_file)._open(create=True).close()
    conn = sqlite3.connect(cfg.work_file, isolation_level=None)
    conn.execute("INSERT INTO events (body) VALUES (?)", (body,))
    conn.close()


def _forge(cfg, **event):
    if event.get("op") == "add":
        event.setdefault("cwd", "/")
    _raw(cfg, json.dumps(event, ensure_ascii=False))


def _ops(cfg):
    conn = sqlite3.connect(cfg.work_file)
    rows = [json.loads(r[0])["op"] for r in conn.execute("SELECT body FROM events ORDER BY seq")]
    conn.close()
    return rows


def _executed(store, checks=(("pytest",),), output=""):
    t = store.add("改履歷", [list(c) for c in checks], NOW, output=output)
    store.start(t.id, "codex", NOW)
    return store.executed(t.id, NOW)


@pytest.mark.parametrize("to", ["verified", "delivered", "accepted"])
def test_forged_move_never_reaches_a_protected_state(cfg, to):
    """F1: the old generic "move" event is not a way in."""
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    _forge(cfg, op="move", id=t.id, to=to, at=NOW.isoformat())
    t = store.get(t.id)
    assert t.state == "new" and t.problems
    with pytest.raises(work.TransitionError):
        store.start(t.id, "codex", NOW)  # a broken task is frozen for the owner to look at


@pytest.mark.parametrize("op", ["deliver", "accept"])
def test_forged_deliver_or_accept_out_of_order_is_rejected(cfg, op):
    store = _store(cfg)
    t = _executed(store)
    _forge(cfg, op=op, id=t.id, where="x", at=NOW.isoformat())
    assert store.get(t.id).state == "executed" and store.get(t.id).problems


def test_forged_verification_without_a_claim_is_rejected(cfg):
    store = _store(cfg)
    t = _executed(store)
    _forge(
        cfg,
        op="verification",
        id=t.id,
        run="r1",
        attempt=1,
        results=[{"argv": ["pytest"], "rc": 0}],
        passed=True,
        at=NOW.isoformat(),
    )
    assert store.get(t.id).state == "executed" and store.get(t.id).problems


def test_verification_outcome_is_derived_not_read(cfg):
    """A verification event saying passed=true with a failing rc still fails."""
    t = work.Task("W1", "g", [["a"]])
    tasks = {"W1": t}
    for ev in (
        {"op": "start", "id": "W1", "executor": "x", "spec": work.spec_digest(t), "at": "t"},
        {"op": "executed", "id": "W1", "attempt": 1, "at": "t"},
        {"op": "claim", "id": "W1", "run": "r", "attempt": 1, "at": NOW.isoformat()},
        {
            "op": "verification",
            "id": "W1",
            "run": "r",
            "attempt": 1,
            "results": [_row(["a"], 1, "failed")],
            "started_at": NOW.isoformat(),
            "passed": True,
            "at": NOW.isoformat(),
        },
    ):
        work.apply(tasks, ev)
    assert t.state == "running" and t.returns == 1


@pytest.mark.parametrize(
    "results",
    [
        [],
        [{"argv": ["other"], "rc": 0, "status": "ok"}],
        [{"argv": ["a"], "rc": 0, "status": "ok"}, {"argv": ["b"], "rc": 0, "status": "ok"}],
    ],
)
def test_results_must_match_the_frozen_checks_exactly(results):
    """F2: zero results (all([]) is True) or the wrong commands are an integrity failure."""
    t = work.Task("W1", "g", [["a"]])
    tasks = {"W1": t}
    for ev in (
        {"op": "start", "id": "W1", "executor": "x", "spec": work.spec_digest(t), "at": "t"},
        {"op": "executed", "id": "W1", "attempt": 1, "at": "t"},
        {"op": "claim", "id": "W1", "run": "r", "attempt": 1, "at": NOW.isoformat()},
    ):
        work.apply(tasks, ev)
    work.apply(
        tasks,
        {
            "op": "verification",
            "id": "W1",
            "run": "r",
            "attempt": 1,
            "results": results,
            "at": NOW.isoformat(),
        },
    )
    assert t.state == "executed" and t.problems


def test_empty_checks_in_the_log_cannot_verify(cfg):
    _forge(cfg, op="add", id="W1221-1", goal="g", checks=[], at=NOW.isoformat())
    store = _store(cfg)
    assert store.get("W1221-1").problems
    with pytest.raises(work.TransitionError):
        store.start("W1221-1", "codex", NOW)


class BlockingSystem(FakeSystem):
    def __init__(self, results=None):
        super().__init__(results)
        self.entered, self.release = threading.Event(), threading.Event()

    def run(self, cmd, timeout_s, cwd=None):
        self.entered.set()
        self.release.wait(5)
        return super().run(cmd, timeout_s)


def test_a_stale_verifier_cannot_certify_a_later_attempt(cfg):
    """F3: A runs checks on attempt 1; meanwhile attempt 1 fails and attempt 2 is reported."""
    store = _store(cfg)
    t = _executed(store)
    slow, out = BlockingSystem(), {}
    th = threading.Thread(target=lambda: out.setdefault("r", _try(store, t.id, slow)))
    th.start()
    assert slow.entered.wait(5)
    # the claim blocks a second verifier while A is running
    with pytest.raises(work.TransitionError, match="正在驗收"):
        work.verify(store, t.id, FakeSystem({"pytest": 1}), NOW)
    slow.release.set()
    th.join(5)
    assert out["r"].state == "verified"  # A finished on the attempt it claimed

    # Abandoned claim + resubmission: an old run id cannot commit.
    t2 = _executed(store)
    claim = store._claim(t2.id, NOW)
    later = NOW + timedelta(seconds=work.CLAIM_STALE_S + 1)
    second = store._claim(t2.id, later)  # the stale claim is taken over
    fail = [_row(["pytest"], 1, "failed")]
    store._finish(t2.id, second, fail, later)  # fails, back to running
    store.executed(t2.id, later)  # attempt 2
    with pytest.raises(work.TransitionError, match="過期"):
        store._finish(t2.id, claim, [_row(["pytest"], 0, "ok")], later)
    assert store.get(t2.id).state == "executed"


def _try(store, tid, system):
    return work.verify(store, tid, system, NOW)


def test_verification_is_one_event(cfg):
    """F6: evidence and the state change are written together."""
    store = _store(cfg)
    t = _executed(store)
    work.verify(store, t.id, FakeSystem(), NOW)
    ops = _ops(cfg)
    assert ops.count("verification") == 1 and "evidence" not in ops and "move" not in ops


def test_a_failed_write_leaves_nothing_behind(cfg, monkeypatch):
    """F6/Q7: an error after the insert, inside the transaction, rolls the insert back."""
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    before = _ops(cfg)
    real = work.WorkStore._commit

    def commit_then_fail(self, conn, snap, ev):
        real(self, conn, snap, ev)  # the row is inserted ...
        raise OSError("disk full")  # ... and then the write fails

    monkeypatch.setattr(work.WorkStore, "_commit", commit_then_fail)
    with pytest.raises(OSError, match="disk full"):
        store.start(t.id, "codex", NOW)
    assert _ops(cfg) == before


def test_start_freezes_checks_inside_the_lock(cfg):
    """F7: the frozen list is whatever the log holds when start commits."""
    store = _store(cfg)
    t = store.add("改履歷", [["a"]], NOW)
    store.add_check(t.id, ["b"], NOW)
    t = store.start(t.id, "codex", NOW)
    assert t.frozen == [["a"], ["b"]]
    store.executed(t.id, NOW)
    assert work.verify(store, t.id, FakeSystem(), NOW).state == "verified"


def test_ids_never_collide_after_a_gap(cfg):
    """F8: W1221-1 and W1221-3 exist; the next one is -4, not a second -3."""
    _forge(cfg, op="add", id="W1221-1", goal="a", checks=[["x"]], at=NOW.isoformat())
    _forge(cfg, op="add", id="W1221-3", goal="b", checks=[["x"]], at=NOW.isoformat())
    t = _store(cfg).add("新的", [["pytest"]], NOW)
    assert t.id == "W1221-4" and t.goal == "新的"


def test_duplicate_add_is_an_integrity_problem(cfg):
    _forge(cfg, op="add", id="W1221-1", goal="a", checks=[["x"]], at=NOW.isoformat())
    _forge(cfg, op="add", id="W1221-1", goal="b", checks=[["y"]], at=NOW.isoformat())
    t = _store(cfg).get("W1221-1")
    assert t.goal == "a" and t.problems


@pytest.mark.parametrize(
    "bad",
    [[], [""], ["py", 3], ["py\x00"], ["py", "a;b"], "pytest", [["nested"]], ["a"] * 65],
)
def test_store_validates_checks_like_the_cli(cfg, bad):
    """F9: the same rule at add, add_check and replay."""
    store = _store(cfg)
    with pytest.raises(ValueError):
        store.add("g", [bad], NOW)
    t = store.add("g", [["ok"]], NOW)
    with pytest.raises(ValueError):
        store.add_check(t.id, bad, NOW)


def test_too_many_checks_are_refused(cfg):
    with pytest.raises(ValueError):
        _store(cfg).add("g", [["ok"]] * (work.MAX_CHECKS + 1), NOW)


def test_quoted_empty_command_is_refused():
    with pytest.raises(ValueError):
        work.parse_check('""')


@pytest.mark.parametrize(
    ("text", "argv"),
    [
        (r"C:\Tools\check.exe C:\work\result.txt", [r"C:\Tools\check.exe", r"C:\work\result.txt"]),
        (r'"C:\Program Files\x.exe" -q', [r"C:\Program Files\x.exe", "-q"]),
        (r"\\server\share\t.exe", [r"\\server\share\t.exe"]),
        (r"check.exe C:\dir\ ", ["check.exe", "C:\\dir\\"]),
        ('["C:\\\\a b\\\\c.exe", "x y"]', [r"C:\a b\c.exe", "x y"]),
    ],
)
def test_windows_paths_keep_their_backslashes(text, argv):
    """F10."""
    assert work.parse_check(text) == argv


class RaisingSystem(FakeSystem):
    def run(self, cmd, timeout_s, cwd=None):
        self.calls.append(cmd)
        if cmd[0] == "boom":
            raise PermissionError("denied")
        return CmdResult(-2 if cmd[0] == "slow" else 0, err="timed out", elapsed_s=0.1)


def test_runner_errors_fail_and_the_other_checks_still_run(cfg):
    """F11."""
    store = _store(cfg)
    t = _executed(store, checks=(("boom",), ("slow",), ("ok",)))
    sys = RaisingSystem()
    t = work.verify(store, t.id, sys, NOW)
    assert t.state == "running"
    assert sys.calls == [["boom"], ["slow"], ["ok"]]
    statuses = [r["status"] for r in t.evidence[-1]["checks"]]
    assert statuses == ["error", "timeout", "ok"]


def test_the_whole_run_has_one_time_budget(cfg):
    """Measured on a monotonic clock, whatever the runner reports (review N11)."""
    store = _store(cfg)
    t = _executed(store, checks=(("a",), ("b",)))
    seen, clock = [], [0.0]

    class Clocked(FakeSystem):
        def run(self, cmd, timeout_s, cwd=None):
            seen.append(timeout_s)
            clock[0] += work.TOTAL_BUDGET_S  # took the whole budget, claims 0.1 s
            return CmdResult(0, elapsed_s=0.1)

    t = work.verify(store, t.id, Clocked(), NOW, clock=lambda: clock[0])
    assert seen == [work.CHECK_TIMEOUT_S]  # b never started: no time left
    assert [r["status"] for r in t.evidence[-1]["checks"]] == ["ok", "skipped"]
    assert t.state == "running"


def test_the_delivered_file_must_be_the_verified_file(cfg, tmp_path):
    """F5."""
    out = tmp_path / "cv.md"
    out.write_text("v1", encoding="utf-8")
    store = _store(cfg)
    t = _executed(store, output=str(out))
    t = work.verify(store, t.id, FakeSystem(), NOW)
    assert t.state == "verified" and t.digest
    with pytest.raises(work.TransitionError, match="別的位置"):
        store.deliver(t.id, str(tmp_path / "other.md"), NOW)
    out.write_text("v2 changed after verification", encoding="utf-8")
    with pytest.raises(work.TransitionError, match="改過"):
        store.deliver(t.id, str(out), NOW)
    out.write_text("v1", encoding="utf-8")
    assert store.deliver(t.id, "", NOW).where == str(out)


def test_a_missing_output_file_fails_verification(cfg, tmp_path):
    store = _store(cfg)
    t = _executed(store, output=str(tmp_path / "nothing.md"))
    t = work.verify(store, t.id, FakeSystem(), NOW)
    assert t.state == "running" and "產出" in t.evidence[-1]["why"]


def test_acceptance_records_the_owner_reply_reference(cfg):
    """F12: agent-attested, with a pointer to the owner's words."""
    store = _store(cfg)
    t = _executed(store)
    work.verify(store, t.id, FakeSystem(), NOW)
    store.deliver(t.id, "drafts/cv.md", NOW)
    t = store.accept(t.id, NOW, ref="聊天 2026-12-21 10:02「可以」")
    assert t.accepted_ref == "聊天 2026-12-21 10:02『可以』"
    assert t.history[-1]["by"] == "agent-attested"


def test_the_brief_does_not_show_command_arguments(cfg):
    """F13: argv can hold paths or tokens; the brief names counts only."""
    store = _store(cfg)
    t = _executed(store, checks=(("tool", "--token", "sk-secret"),))
    work.verify(store, t.id, FakeSystem(), NOW)
    store.deliver(t.id, "drafts/cv.md", NOW)
    items = [i for i in collect(FakeSystem(), cfg, NOW) if i.source == "work"]
    assert "sk-secret" not in items[0].detail and "1 項驗收" in items[0].detail


def test_a_broken_task_is_named_in_the_brief(cfg):
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    _forge(cfg, op="move", id=t.id, to="verified", at=NOW.isoformat())
    items = [i for i in collect(FakeSystem(), cfg, NOW) if i.source == "work"]
    assert any("紀錄有問題" in i.title for i in items)


def test_the_worker_note_survives_reload_and_counts_for_nothing(cfg):
    """F14."""
    store = _store(cfg)
    t = store.add("改履歷", [["lint"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW, note="全部通過了")
    t = work.WorkStore(cfg.work_file).get(t.id)
    assert t.history[-1]["note"] == "全部通過了"
    assert work.verify(store, t.id, FakeSystem({"lint": 1}), NOW).state == "running"


def test_evidence_has_full_separate_digests_and_both_times(cfg):
    """F15."""
    store = _store(cfg)
    t = _executed(store)
    later = NOW + timedelta(minutes=3)

    class Slow(FakeSystem):
        def now(self):
            return later

    t = work.verify(store, t.id, Slow(), NOW)
    ev = t.evidence[-1]
    r = ev["checks"][0]
    assert len(r["out_sha256"]) == 64 and len(r["err_sha256"]) == 64
    assert ev["started_at"] == NOW.isoformat(timespec="seconds")
    assert ev["at"] == later.isoformat(timespec="seconds")


def _random_run(cfg, seed):
    """Live writes and replay of any (also forged) sequence: a task in verified, delivered
    or accepted always has passing evidence for its current attempt and frozen checks."""
    rng = random.Random(seed)
    store = _store(cfg)
    ids = [store.add("g", [["a"], ["b"]], NOW).id for _ in range(2)]
    ops = ["start", "executed", "verify", "deliver", "accept", "forge"]
    reached = set()
    for _ in range(40):
        tid, op = rng.choice(ids), rng.choice(ops)
        try:
            if op == "start":
                store.start(tid, "x", NOW)
            elif op == "executed":
                store.executed(tid, NOW)
            elif op == "verify":
                work.verify(store, tid, FakeSystem({"b": rng.choice([0, 1])}), NOW)
            elif op == "deliver":
                store.deliver(tid, "d", NOW)
            elif op == "accept":
                store.accept(tid, NOW, ref="x")
            else:
                ev = rng.choice(
                    [
                        {"op": "move", "to": "verified"},
                        {"op": "verification", "run": "r", "attempt": 1, "results": []},
                        {"op": "deliver", "where": "d"},
                        {"op": "accept"},
                        {"op": "check", "check": ["true"]},
                        {"op": "executed", "attempt": 9},
                        "claimed",
                    ]
                )
                if ev == "claimed":  # forged results under the task's real claim
                    live = store.get(tid)
                    run = live.claim["run"] if live.claim else store._claim(tid, NOW)
                    ev = {
                        "op": "verification",
                        "run": run,
                        "attempt": live.attempt,
                        "results": [
                            {"argv": ["a"], "rc": 0, "status": "skipped"},
                            {"argv": ["b"], "rc": 0, "status": "ok"},
                        ],
                    }
                _forge(cfg, id=tid, at=NOW.isoformat(), **ev)
        except (work.TransitionError, ValueError):
            pass
        replayed = work.WorkStore(cfg.work_file).all()
        for t in replayed.values():
            reached.add(t.state)
            if t.state in ("verified", "delivered", "accepted"):
                ev = t.evidence[-1]
                assert ev["attempt"] == t.attempt
                # a check added before start is a legitimate edit; after start it is not
                assert [r["argv"] for r in ev["checks"]] == t.frozen == t.checks
                assert all(r["rc"] == 0 and r["status"] == "ok" for r in ev["checks"])
    return reached


@pytest.mark.parametrize("seed", range(40))
def test_random_event_sequences_keep_the_invariant(cfg, seed):
    """Live writes and replay of any (also forged) sequence: a task in verified, delivered
    or accepted always has passing evidence for its current attempt and frozen checks."""
    _random_run(cfg, seed)


def test_random_sequences_actually_reach_every_state(tmp_path):
    """Review N14: the invariant test above is not vacuous."""
    seen = set()
    for seed in range(40):
        cfg = SecretaryConfig(work_file=str(tmp_path / f"w{seed}.sqlite3"))
        seen |= _random_run(cfg, seed)
    assert {"running", "executed", "verified", "delivered", "accepted"} <= seen


# --- GPT re-review of #101 (N1–N14) -------------------------------------------


def test_only_verify_can_claim_or_record_results(cfg):
    """N1: claim and finish are internal; the CLI has no way to call them. Real separation
    needs the worker to lack access to this code and file (assumption A1)."""
    public = {n for n in vars(work.WorkStore) if not n.startswith("_")}
    assert public == {"add", "add_check", "start", "executed", "reopen", "deliver", "accept",
                      "all", "get", "snapshot"}  # fmt: skip
    for cmd in ("claim", "finish", "verified"):
        with pytest.raises(SystemExit):
            run(["work", cmd, "W1221-1"], FakeSystem(), cfg)


def test_editing_the_add_line_after_start_is_caught(cfg):
    """N3: the spec (goal, checks, output) is pinned by start."""
    store = _store(cfg)
    t = _executed(store)
    conn = sqlite3.connect(cfg.work_file, isolation_level=None)
    conn.execute(
        "UPDATE events SET body = replace(body, '[\"pytest\"]', '[\"true\"]') WHERE seq = 1"
    )
    conn.close()
    t = store.get(t.id)
    assert t.problems
    with pytest.raises(work.TransitionError):
        work.verify(store, t.id, FakeSystem(), NOW)


def test_a_verifier_that_lost_its_claim_runs_nothing_more(cfg):
    """N4: blocked past the claim's life, verifier A is taken over by B; A stops before its
    next command and cannot record anything."""
    store = _store(cfg)
    t = _executed(store, checks=(("a",), ("b",)))
    slow, out = BlockingSystem(), {}

    def go():
        try:
            work.verify(store, t.id, slow, NOW)
        except work.TransitionError as exc:
            out["err"] = str(exc)

    th = threading.Thread(target=go)
    th.start()
    assert slow.entered.wait(5)
    store._claim(t.id, NOW + timedelta(seconds=work.CLAIM_STALE_S + 1))  # B takes over
    slow.release.set()
    th.join(5)
    assert slow.calls == [["a"]]  # "b" never ran for A
    assert "驗收" in out["err"]
    assert store.get(t.id).state == "executed" and store.get(t.id).evidence == []


@pytest.mark.parametrize(
    "row",
    [
        {"argv": ["pytest"], "rc": 0, "status": "skipped"},
        {"argv": ["pytest"], "rc": 0, "status": "failed"},
        {"argv": ["pytest"], "rc": 1, "status": "ok"},
        {"argv": ["pytest"], "rc": True, "status": "ok"},
        {"argv": ["pytest"], "rc": 0},
        {"argv": ["pytest"], "rc": 0, "status": "ok", "out_sha256": "zz"},
    ],
)
def test_result_rows_must_be_self_consistent(cfg, row):
    """N5: a forged row under the real claim is an integrity failure, not a pass."""
    store = _store(cfg)
    t = _executed(store)
    run_id = store._claim(t.id, NOW)
    _forge(cfg, op="verification", id=t.id, run=run_id, attempt=1, results=[row],
           at=NOW.isoformat())  # fmt: skip
    t = store.get(t.id)
    assert t.state == "executed" and t.problems


def test_attempt_must_be_a_real_integer(cfg):
    store = _store(cfg)
    t = store.add("g", [["pytest"]], NOW)
    store.start(t.id, "x", NOW)
    _forge(cfg, op="executed", id=t.id, attempt=True, at=NOW.isoformat())
    assert store.get(t.id).problems


def test_output_replaced_during_the_checks_fails(cfg, tmp_path):
    """N6: hashed before and after the checks."""
    out = tmp_path / "cv.md"
    out.write_text("v1", encoding="utf-8")
    store = _store(cfg)
    t = _executed(store, output=str(out))

    class Swapper(FakeSystem):
        def run(self, cmd, timeout_s, cwd=None):
            out.write_text("v2 swapped while checking", encoding="utf-8")
            return super().run(cmd, timeout_s, cwd)

    t = work.verify(store, t.id, Swapper(), NOW)
    assert t.state == "running" and "換過" in t.evidence[-1]["why"]


def test_reopen_lets_a_changed_file_be_verified_again(cfg, tmp_path):
    """N7."""
    out = tmp_path / "cv.md"
    out.write_text("v1", encoding="utf-8")
    store = _store(cfg)
    t = _executed(store, output=str(out))
    work.verify(store, t.id, FakeSystem(), NOW)
    out.write_text("v2", encoding="utf-8")
    with pytest.raises(work.TransitionError):
        store.deliver(t.id, "", NOW)
    t = store.reopen(t.id, NOW, why="改了一句")
    assert t.state == "running" and len(t.evidence) == 1
    store.executed(t.id, NOW)
    t = work.verify(store, t.id, FakeSystem(), NOW)
    assert t.state == "verified" and t.attempt == 2
    assert store.deliver(t.id, "", NOW).state == "delivered"


def test_output_must_be_a_regular_file_path_resolved_at_creation(cfg, tmp_path, monkeypatch):
    """N8: resolved once; directories refused; hashing happens outside the store lock."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "cv.md").write_text("v1", encoding="utf-8")
    store = _store(cfg)
    t = store.add("g", [["pytest"]], NOW, output="cv.md")
    assert t.output == str((tmp_path / "cv.md").resolve())
    with pytest.raises(ValueError):
        store.add("g", [["pytest"]], NOW, output=str(tmp_path))
    store.start(t.id, "x", NOW)
    store.executed(t.id, NOW)
    work.verify(store, t.id, FakeSystem(), NOW)
    held = []
    real = work.file_digest

    def probe(p):
        # another writer can start a transaction while the file is hashed
        conn = sqlite3.connect(cfg.work_file, timeout=0, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
            held.append(False)
        except sqlite3.OperationalError:
            held.append(True)
        finally:
            conn.close()
        return real(p)

    monkeypatch.setattr(work, "file_digest", probe)
    store.deliver(t.id, "", NOW)
    assert held == [False]


def test_an_unreadable_row_stops_writes(cfg):
    """N9: a skipped check row would let the task verify with fewer checks."""
    store = _store(cfg)
    t = store.add("g", [["a"]], NOW)
    _raw(cfg, '{"op": "check", "id": "' + t.id + '", "check": ["b"], "at": BROKEN}')
    with pytest.raises(work.TransitionError, match="讀不懂"):
        store.start(t.id, "x", NOW)
    assert any("看不懂" in i.title for i in collect(FakeSystem(), cfg, NOW) if i.source == "work")


def test_a_check_row_without_an_id_stops_writes(cfg):
    """P6: an event no task owns is corruption, not something to skip."""
    store = _store(cfg)
    t = store.add("g", [["a"]], NOW)
    _forge(cfg, op="check", check=["b"], at=NOW.isoformat())
    with pytest.raises(work.TransitionError):
        store.start(t.id, "x", NOW)


def test_checks_run_in_the_folder_the_task_was_created_in(cfg, tmp_path, monkeypatch):
    """P4: created in A, verified from B: the checks still see A."""
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "cv.md").write_text("A", encoding="utf-8")
    (b / "cv.md").write_text("B", encoding="utf-8")
    monkeypatch.chdir(a)
    store = _store(cfg)
    t = store.add("g", [["check"]], NOW, output="cv.md")
    store.start(t.id, "x", NOW)
    store.executed(t.id, NOW)
    monkeypatch.chdir(b)
    sys = FakeSystem()
    seen = []
    sys.run = lambda cmd, timeout_s, cwd=None: seen.append(cwd) or CmdResult(0, elapsed_s=0.1)
    t = work.verify(store, t.id, sys, NOW)
    assert seen == [str(a.resolve())] and t.output == str((a / "cv.md").resolve())


def test_the_real_runner_uses_the_folder(tmp_path):
    import sys as _sys

    from ai_workbench.doctor.system import RealSystem

    res = RealSystem().run(
        [_sys.executable, "-c", "import os;print(os.getcwd())"], 30, cwd=str(tmp_path)
    )
    assert res.rc == 0 and res.out.strip() == str(tmp_path)


@pytest.mark.parametrize("name", ["cv「1」.md", "a  b.md"])
def test_unusual_output_names_can_be_delivered(cfg, tmp_path, name):
    """P3: the path is kept exactly, never rewritten by the display escaper."""
    out = tmp_path / name
    out.write_text("v1", encoding="utf-8")
    store = _store(cfg)
    t = _executed(store, output=str(out))
    work.verify(store, t.id, FakeSystem(), NOW)
    assert store.deliver(t.id, "", NOW).where == str(out)


def test_a_check_that_ends_past_the_total_budget_does_not_pass(cfg):
    """P9."""
    store = _store(cfg)
    t = _executed(store)
    clock = [0.0]

    class Late(FakeSystem):
        def run(self, cmd, timeout_s, cwd=None):
            clock[0] += work.TOTAL_BUDGET_S + 5  # ignored its timeout
            return CmdResult(0, out="", elapsed_s=1.0)

    t = work.verify(store, t.id, Late(), NOW, clock=lambda: clock[0])
    assert t.state == "running" and t.evidence[-1]["checks"][0]["status"] == "overtime"


@pytest.mark.parametrize("missing", ["seconds", "out_sha256", "err_sha256"])
def test_a_passing_row_must_be_complete(cfg, missing):
    """Re-review N5."""
    store = _store(cfg)
    t = _executed(store)
    run_id = store._claim(t.id, NOW)
    row = {"argv": ["pytest"], "rc": 0, "status": "ok", "seconds": 0.1,
           "out_sha256": "0" * 64, "err_sha256": "0" * 64}  # fmt: skip
    del row[missing]
    _forge(cfg, op="verification", id=t.id, run=run_id, attempt=1, results=[row],
           at=NOW.isoformat())  # fmt: skip
    assert store.get(t.id).problems


def test_a_rejected_result_releases_the_claim(cfg, monkeypatch):
    """P5: a runner that rewrites argv makes the result unrecordable; the claim is freed."""
    store = _store(cfg)
    t = _executed(store)
    real = work._run_one
    monkeypatch.setattr(
        work, "_run_one", lambda s, a, to, cwd: {**real(s, a, to, cwd), "argv": ["x"]}
    )
    with pytest.raises(work.TransitionError):
        work.verify(store, t.id, FakeSystem(), NOW)
    assert store.get(t.id).claim is None


def test_delivery_is_bound_to_the_verification_it_saw(cfg):
    """P8."""
    store = _store(cfg)
    t = _executed(store)
    work.verify(store, t.id, FakeSystem(), NOW)
    _forge(cfg, op="deliver", id=t.id, where="d", run="someone-else", at=NOW.isoformat())
    assert store.get(t.id).problems


def test_a_slow_live_verifier_keeps_its_claim(cfg):
    """Re-review N4/Q7: each check renews the claim. Checks 15 minutes apart: during the
    third (35+ minutes after the first claim) nobody may take over, which only holds if
    the renewals really moved the claim forward."""
    store = _store(cfg)
    t = _executed(store, checks=(("a",), ("b",), ("c",)))
    step = timedelta(minutes=15)
    times = iter(NOW + step * i for i in range(20))
    stolen = []

    class Slow(FakeSystem):
        def now(self):
            return next(times)

        def run(self, cmd, timeout_s, cwd=None):
            if cmd == ["c"]:
                late = NOW + timedelta(seconds=work.CLAIM_STALE_S + 60)
                try:
                    store._claim(t.id, late)
                    stolen.append(True)
                except work.TransitionError:
                    stolen.append(False)
            return super().run(cmd, timeout_s, cwd)

    t = work.verify(store, t.id, Slow(), NOW)
    assert stolen == [False] and t.state == "verified"


def test_two_verifiers_at_once_run_the_checks_once(cfg):
    """P14: separate stores, same database."""
    store_a, store_b = _store(cfg), work.WorkStore(cfg.work_file)
    t = _executed(store_a)
    slow, out = BlockingSystem(), {}
    th = threading.Thread(target=lambda: out.setdefault("a", work.verify(store_a, t.id, slow, NOW)))
    th.start()
    assert slow.entered.wait(5)
    other = FakeSystem()
    with pytest.raises(work.TransitionError):
        work.verify(store_b, t.id, other, NOW)
    slow.release.set()
    th.join(5)
    assert other.calls == [] and out["a"].state == "verified"


def test_a_new_process_sees_the_released_claim(cfg, monkeypatch):
    """P14: restart after a crash inside verify."""
    store = _store(cfg)
    t = _executed(store)
    monkeypatch.setattr(
        work, "_run_one", lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    with pytest.raises(KeyboardInterrupt):
        work.verify(store, t.id, FakeSystem(), NOW)
    monkeypatch.undo()
    fresh = work.WorkStore(cfg.work_file)
    assert fresh.get(t.id).claim is None
    assert work.verify(fresh, t.id, FakeSystem(), NOW).state == "verified"


@pytest.mark.parametrize("bad_id", ["W1221-²", "W1221-1x", "../x", "W1221-1234567"])
def test_odd_ids_in_the_log_are_problems_not_crashes(cfg, bad_id):
    """N10."""
    _forge(cfg, op="add", id=bad_id, goal="g", checks=[["x"]], at=NOW.isoformat())
    store = _store(cfg)
    assert store.add("新的", [["x"]], NOW).id == "W1221-1"
    assert any(t.problems for t in store.all().values())


def test_an_orphan_event_stops_writes_and_its_id_is_reserved(cfg):
    _forge(cfg, op="start", id="W1221-7", executor="x", at=NOW.isoformat())
    store = _store(cfg)
    with pytest.raises(work.TransitionError):
        store.add("新的", [["x"]], NOW)
    snap = store.snapshot()
    assert snap.orphans and "W1221-7" in snap.seen_ids


def test_an_error_outside_the_runner_releases_the_claim(cfg, monkeypatch):
    """N11."""
    store = _store(cfg)
    t = _executed(store)
    monkeypatch.setattr(work, "_run_one", lambda *a, **k: (_ for _ in ()).throw(MemoryError()))
    with pytest.raises(MemoryError):
        work.verify(store, t.id, FakeSystem(), NOW)
    assert store.get(t.id).claim is None
    monkeypatch.undo()
    assert work.verify(store, t.id, FakeSystem(), NOW).state == "verified"


def test_naive_times_are_refused(cfg):
    """N13."""
    store = _store(cfg)
    t = _executed(store)
    with pytest.raises(ValueError):
        work.verify(store, t.id, FakeSystem(), NOW.replace(tzinfo=None))


def test_acceptance_needs_a_reference(cfg):
    """F12: the owner's reply must be pointed to."""
    store = _store(cfg)
    t = _executed(store)
    work.verify(store, t.id, FakeSystem(), NOW)
    store.deliver(t.id, "d", NOW)
    with pytest.raises(ValueError):
        store.accept(t.id, NOW, ref="  ")


def _race_once(store):
    t = store.add("g", [["a"]], NOW)
    barrier = threading.Barrier(2)

    def add():
        barrier.wait()
        with contextlib.suppress(work.TransitionError):
            store.add_check(t.id, ["b"], NOW)

    def start():
        barrier.wait()
        store.start(t.id, "x", NOW)

    threads = [threading.Thread(target=add), threading.Thread(target=start)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(5)
    return store.get(t.id)


def test_start_and_add_check_race_consistently(cfg):
    """F7/N14: whichever wins, the frozen list equals the task's checks."""
    store = _store(cfg)
    for _ in range(10):
        got = _race_once(store)
        assert got.frozen == got.checks and not got.problems


# --- GPT re-review 3 (Q1–Q8, N4) ---------------------------------------------------


@pytest.mark.parametrize("exe", ["./check.sh", "tools/check.sh"])
def test_relative_programs_resolve_in_the_task_folder(tmp_path, monkeypatch, exe):
    """Q1: a check written as a relative path runs the task folder's program, not the one
    in whatever folder `secretary` happens to be started from."""
    import os as _os
    import stat

    from ai_workbench.doctor.system import RealSystem

    if _os.name == "nt":
        pytest.skip("shell scripts")
    a, b = tmp_path / "a", tmp_path / "b"
    for folder, word in ((a, "A"), (b, "B")):
        target = folder / exe
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(f"#!/bin/sh\necho {word}\n", encoding="utf-8")
        target.chmod(target.stat().st_mode | stat.S_IEXEC)
    monkeypatch.chdir(b)
    res = RealSystem().run([exe], 30, cwd=str(a))
    assert res.rc == 0 and res.out.strip() == "A"


def test_a_second_verifier_waits_out_even_a_very_long_check(cfg):
    """N4: the whole verification holds a per-task lock, so even a check stuck past the
    claim's life (laptop asleep) is not run a second time by another verifier."""
    store = _store(cfg)
    t = _executed(store)
    slow = BlockingSystem()
    th = threading.Thread(target=lambda: work.verify(store, t.id, slow, NOW))
    th.start()
    assert slow.entered.wait(5)
    other = FakeSystem()
    later = NOW + timedelta(seconds=work.CLAIM_STALE_S * 3)
    with pytest.raises(work.TransitionError, match="正在驗收"):
        work.verify(work.WorkStore(cfg.work_file), t.id, other, later)
    slow.release.set()
    th.join(5)
    assert other.calls == []


def test_a_file_that_is_not_a_database_is_closed_and_named(cfg):
    """Q2 + N2: an old work.jsonl (or any non-database) gives a clear error and leaves
    the file free to rename."""
    import os as _os

    with open(cfg.work_file, "w", encoding="utf-8") as fh:
        fh.write('{"op": "add"}\n')
    store = _store(cfg)
    with pytest.raises(ValueError, match="不是工作紀錄"):
        store.all()
    with pytest.raises(ValueError, match="不是工作紀錄"):
        store.add("g", [["a"]], NOW)
    _os.replace(cfg.work_file, cfg.work_file + ".old")


def test_reading_never_changes_another_database(cfg):
    """Q3: pointing work_file at some other SQLite file only reads, and says so."""
    other = sqlite3.connect(cfg.work_file)
    other.execute("CREATE TABLE notes (x)")
    other.commit()
    other.close()
    with pytest.raises(ValueError, match="不是工作紀錄"):
        _store(cfg).all()
    conn = sqlite3.connect(cfg.work_file)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert tables == {"notes"}


def test_reading_a_missing_log_creates_nothing(cfg):
    import os as _os

    assert _store(cfg).all() == {}
    assert not _os.path.exists(cfg.work_file)


@pytest.mark.parametrize(
    "change",
    [
        {"seconds": float("nan")},
        {"seconds": float("inf")},
        {"out_sha256": "0" * 64 + "\n"},
    ],
)
def test_evidence_values_must_be_real(cfg, change):
    """Q4."""
    store = _store(cfg)
    t = _executed(store)
    run_id = store._claim(t.id, NOW)
    row = {**_row(["pytest"], 0, "ok"), **change}
    _forge(cfg, op="verification", id=t.id, run=run_id, attempt=1, results=[row],
           started_at=NOW.isoformat(), at=NOW.isoformat())  # fmt: skip
    assert store.get(t.id).problems


@pytest.mark.parametrize(
    "change", [{"run": ""}, {"started_at": ""}, {"started_at": "2026-12-21T02:00"}]
)
def test_a_verification_needs_its_run_and_an_aware_start(cfg, change):
    """Q4."""
    store = _store(cfg)
    t = _executed(store)
    run_id = store._claim(t.id, NOW)
    ev = {"op": "verification", "id": t.id, "run": run_id, "attempt": 1,
          "results": [_row(["pytest"], 0, "ok")], "started_at": NOW.isoformat(),
          "at": NOW.isoformat(), **change}  # fmt: skip
    _forge(cfg, **ev)
    assert store.get(t.id).problems


def test_a_broken_log_is_not_reported_as_a_takeover(cfg):
    """Q5: corruption mid-verify surfaces as corruption."""
    store = _store(cfg)
    t = _executed(store, checks=(("a",), ("b",)))

    class Corrupting(FakeSystem):
        def run(self, cmd, timeout_s, cwd=None):
            if cmd == ["a"]:
                _raw(cfg, "not json")
            return super().run(cmd, timeout_s, cwd)

    with pytest.raises(work.TransitionError, match="讀不懂"):
        work.verify(store, t.id, Corrupting(), NOW)


def test_a_clock_failure_still_releases_the_claim(cfg):
    """Q5: if reading the time fails, the claim is released with the start time."""
    store = _store(cfg)
    t = _executed(store)

    class NoClock(FakeSystem):
        def now(self):
            raise RuntimeError("no clock")

    with pytest.raises(RuntimeError):
        work.verify(store, t.id, NoClock(), NOW)
    assert store.get(t.id).claim is None


@pytest.mark.parametrize("cwd", ["", "relative/dir"])
def test_replay_needs_an_absolute_working_folder(cfg, cwd):
    """Q8."""
    ev = {"op": "add", "id": "W1221-1", "goal": "g", "checks": [["a"]], "cwd": cwd}
    _forge(cfg, at=NOW.isoformat(), **ev)
    assert _store(cfg).get("W1221-1").problems
