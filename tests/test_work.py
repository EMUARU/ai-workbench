"""Verification gate (ADR 0020 build step 2; proof invariants I2 and I4, issue #59).

A task is "verified" only when the gate itself ran the acceptance checks that were fixed
before the work started and every one passed. Nothing a worker says moves it there.
"""

import json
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

    def run(self, cmd, timeout_s):
        self.calls.append(cmd)
        return CmdResult(self.results.get(cmd[0], 0), out="ok\n", elapsed_s=0.1)


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "c.jsonl"),
        decisions_file=str(tmp_path / "d.jsonl"),
        work_file=str(tmp_path / "work.jsonl"),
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
    t = store.accept(t.id, NOW)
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
            store.accept(t.id, NOW)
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
    store = _store(cfg)
    t = store.add("改履歷", [["pytest"]], NOW)
    store.start(t.id, "codex", NOW)
    store.executed(t.id, NOW)
    with open(cfg.work_file, "a", encoding="utf-8") as fh:  # a worker edits the log
        fh.write(json.dumps({"op": "check", "id": t.id, "check": ["true"]}) + "\n")
    t = work.verify(store, t.id, FakeSystem(), NOW)
    assert t.state == "running" and "條件在動工後被改過" in t.evidence[-1]["why"]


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
    store.accept(t.id, NOW)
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


def test_standing_orders_say_done_means_verified(cfg):
    from ai_workbench.secretary import orders

    text = orders.render(cfg)
    assert "secretary work add" in text and "secretary work verify" in text
    assert "沒有通過 verify 不能說完成" in text
