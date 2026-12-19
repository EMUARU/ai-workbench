"""Prepared work (ADR 0020 build step 1; docs/proofs/service-team.md §3).

The head of staff starts preparing early enough that the decision reaches the owner
in a scheduled brief, prepares drafts only, and every decision carries options and a
recommendation. Nothing here may interrupt the owner on its own.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.doctor.system import CmdResult
from ai_workbench.secretary import prep
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.engine import Secretary, State
from ai_workbench.secretary.model import Urgency
from ai_workbench.secretary.sources import collect

MON_0959 = datetime(2026, 12, 21, 1, 59, tzinfo=UTC)  # Monday 09:59 Taipei
JOB = {
    "id": "job-scout",
    "title": "找工作：新職缺與履歷草稿",
    "days": ["mon", "thu"],
    "at": "10:00",
    "instructions": "用 tw-job-scout 技能找新職缺並評分，前 3 名各寫一份客製履歷草稿。",
}


class FakeSystem:
    def __init__(self, now=MON_0959, rc=0):
        self.t, self.rc, self.calls = now, rc, []

    def now(self):
        return self.t

    def run(self, cmd, timeout_s):
        self.calls.append(cmd)
        return CmdResult(self.rc, "")


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "commitments.jsonl"),
        decisions_file=str(tmp_path / "decisions.jsonl"),
        quota_ledger=str(tmp_path / "ledger" / "quota-daily.csv"),
        github_enabled=False,
        prep_enabled=True,
        prep_hours=4,
        prep_routines=[JOB],
    )


# --- when to start -------------------------------------------------------------


def test_longest_gap_between_briefs():
    assert prep.max_brief_gap_hours(["08:30", "21:00"]) == 12.5
    assert prep.max_brief_gap_hours(["21:00", "08:30"]) == 12.5
    assert prep.max_brief_gap_hours(["09:00"]) == 24


def test_commitment_prep_starts_one_brief_gap_plus_prep_time_before_due(cfg):
    store = CommitmentStore(cfg.commitments_file)
    due = MON_0959 + timedelta(days=2)
    c = store.add("回覆報價", MON_0959, due.isoformat())
    start = due - timedelta(hours=12.5 + 4)
    assert prep.due_jobs(cfg, start - timedelta(minutes=1), {}) == []
    jobs = prep.due_jobs(cfg, start, {})
    assert [j.key for j in jobs] == [f"commit:{c.id}:{c.due}"]
    # Lemma (proof §3): started this early, a brief falls between done and due.
    assert due - start >= timedelta(hours=12.5 + cfg.prep_hours)


def test_commitment_prep_runs_once_and_again_after_a_snooze(cfg):
    store = CommitmentStore(cfg.commitments_file)
    c = store.add("回覆報價", MON_0959, (MON_0959 + timedelta(hours=10)).isoformat())
    first = prep.due_jobs(cfg, MON_0959, {})
    started = {first[0].key: MON_0959.isoformat()}
    assert prep.due_jobs(cfg, MON_0959, started) == []
    store.snooze(c.id, (MON_0959 + timedelta(days=5)).isoformat())
    later = MON_0959 + timedelta(days=5, hours=-10)  # inside the new lead time
    assert len(prep.due_jobs(cfg, later, started)) == 1


def test_no_prep_without_due_after_due_or_when_closed(cfg):
    store = CommitmentStore(cfg.commitments_file)
    cfg.prep_routines = []
    store.add("沒期限的事", MON_0959)
    store.add("已逾期", MON_0959, (MON_0959 - timedelta(hours=1)).isoformat())
    done = store.add("做完了", MON_0959, (MON_0959 + timedelta(hours=3)).isoformat())
    store.done(done.id, MON_0959)
    assert prep.due_jobs(cfg, MON_0959, {}) == []


def test_routine_fires_on_its_days_after_its_time_once_a_day(cfg):
    assert prep.due_jobs(cfg, MON_0959, {}) == []
    at10 = MON_0959 + timedelta(minutes=1)
    jobs = prep.due_jobs(cfg, at10, {})
    assert [j.key for j in jobs] == ["routine:job-scout:2026-12-21"]
    started = {jobs[0].key: at10.isoformat()}
    assert prep.due_jobs(cfg, at10 + timedelta(hours=3), started) == []
    assert prep.due_jobs(cfg, at10 + timedelta(days=1), started) == []  # Tuesday
    assert len(prep.due_jobs(cfg, at10 + timedelta(days=3), started)) == 1  # Thursday


def test_prep_message_is_drafts_only_and_ends_in_a_decision(cfg):
    job = prep.due_jobs(cfg, MON_0959 + timedelta(minutes=1), {})[0]
    text = prep.prep_message(job, "secretary")
    assert "只做草稿" in text
    for outward in ("寄出", "投遞", "送出", "合併", "push", "付款"):
        assert outward in text  # each is named as forbidden
    assert f"secretary decide add --prep {job.key}" in text
    assert f"secretary prep done {job.key}" in text
    assert "sessions_spawn" in text
    assert "NO_REPLY" in text  # handing off is not a message to the owner


# --- decisions -------------------------------------------------------------------


def test_a_decision_needs_two_options_and_a_valid_recommendation(cfg):
    store = prep.DecisionStore(cfg.decisions_file)
    with pytest.raises(ValueError):
        store.add("要投嗎？", ["投"], 1, MON_0959)
    with pytest.raises(ValueError):
        store.add("要投嗎？", ["投", "不投"], 3, MON_0959)
    d = store.add("要投哪幾家？", ["投 A、B", "只投 A"], 1, MON_0959, prep_key="k")
    assert [x.id for x in store.open()] == [d.id]
    store.answer(d.id, 2, MON_0959)
    assert store.open() == []
    assert store.all()[d.id].answer == 2


def test_open_decisions_go_to_the_brief_and_never_push(cfg):
    prep.DecisionStore(cfg.decisions_file).add("要投哪幾家？", ["投 A、B", "只投 A"], 1, MON_0959)
    items = [i for i in collect(FakeSystem(), cfg, MON_0959) if i.source == "decision"]
    assert len(items) == 1 and items[0].urgency == Urgency.INFO
    assert "推薦：投 A、B" in items[0].detail
    sec = Secretary(cfg, State())
    assert sec.checkin(items, MON_0959)["fire"] is False
    assert "要投哪幾家？" in sec.brief(items, MON_0959)["markdown"]


def test_prep_that_never_reported_back_shows_in_the_brief(cfg):
    started = MON_0959 - timedelta(hours=5)
    prep.PrepState(cfg).mark_started("routine:job-scout:2026-12-20", started)
    items = [i for i in collect(FakeSystem(), cfg, MON_0959) if i.source == "prep"]
    assert len(items) == 1 and "沒有回報" in items[0].title
    prep.PrepState(cfg).mark_done("routine:job-scout:2026-12-20", MON_0959)
    assert [i for i in collect(FakeSystem(), cfg, MON_0959) if i.source == "prep"] == []


# --- command line ------------------------------------------------------------------


def test_prep_tick_hands_each_job_to_the_agent_once(cfg):
    sys = FakeSystem(MON_0959 + timedelta(minutes=1))
    code, out = run(["prep", "tick"], sys, cfg)
    assert code == 0 and json.loads(out)["started"] == ["routine:job-scout:2026-12-21"]
    assert any("system" in c and "event" in c for c in sys.calls)
    calls = len(sys.calls)
    run(["prep", "tick"], sys, cfg)
    assert len(sys.calls) == calls  # already started


def test_prep_tick_retries_when_openclaw_is_down(cfg):
    sys = FakeSystem(MON_0959 + timedelta(minutes=1), rc=1)
    assert json.loads(run(["prep", "tick"], sys, cfg)[1])["started"] == []
    sys.rc = 0
    assert json.loads(run(["prep", "tick"], sys, cfg)[1])["started"] != []


def test_prep_is_off_unless_enabled(cfg):
    cfg.prep_enabled = False
    sys = FakeSystem(MON_0959 + timedelta(minutes=1))
    assert json.loads(run(["prep", "tick"], sys, cfg)[1]) == {"enabled": False, "started": []}
    assert sys.calls == []


def test_decide_and_prep_done_commands(cfg):
    sys = FakeSystem()
    code, out = run(
        ["decide", "add", "要投哪幾家？", "--option", "投 A、B", "--option", "只投 A",
         "--recommend", "1", "--prep", "k1"],
        sys,
        cfg,
    )  # fmt: skip
    assert code == 0 and "D1221-1" in out
    assert run(["decide", "add", "只有一個？", "--option", "好"], sys, cfg)[0] == 1
    assert "D1221-1" in run(["decide", "list"], sys, cfg)[1]
    assert run(["decide", "answer", "D1221-1", "2"], sys, cfg)[0] == 0
    assert run(["prep", "done", "k1"], sys, cfg)[0] == 0


# --- config ------------------------------------------------------------------------


def test_prep_config_section(tmp_path):
    path = tmp_path / "s.toml"
    path.write_text(
        '[prep]\nprep_enabled = true\nprep_hours = 6\nbrief_times = ["08:30", "21:00"]\n'
        '[[prep.prep_routines]]\nid = "job-scout"\ntitle = "找工作"\ndays = ["mon"]\n'
        'at = "10:00"\ninstructions = "搜職缺"\n',
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.prep_enabled and cfg.prep_hours == 6 and cfg.prep_routines[0]["id"] == "job-scout"


def test_bad_routine_is_rejected(cfg):
    cfg.prep_routines = [{**JOB, "days": ["someday"]}]
    with pytest.raises(ValueError):
        prep.due_jobs(cfg, MON_0959, {})


def test_standing_orders_say_how_to_record_the_owners_choice(cfg):
    from ai_workbench.secretary import orders

    text = orders.render(cfg)
    assert "secretary decide answer <ID> <選項>" in text
    assert "secretary decide drop <ID>" in text


def test_old_prep_records_are_pruned(cfg):
    state = prep.PrepState(cfg)
    state.mark_started("routine:job-scout:2026-11-01", MON_0959 - timedelta(days=30))
    state.mark_started("routine:job-scout:2026-12-21", MON_0959)
    assert list(state.load()["started"]) == ["routine:job-scout:2026-12-21"]
