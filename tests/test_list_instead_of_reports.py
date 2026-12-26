"""The list instead of reports (#157): what is outside is on the phone panel, and with
``checkin.reports`` off at most one short push takes the place of each report.

Theorem 3 of docs/proofs/service-team.md with reports off: at most
len(brief_times) + D + C interruptions a day, and nothing is told after it was due."""

import json
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.doctor.system import CmdResult
from ai_workbench.panel import view
from ai_workbench.secretary import jobs, orders, outside, prep, push, sources
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.engine import Secretary, State
from ai_workbench.secretary.model import Item, Urgency

MORNING = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)  # 08:00 in Taipei
HALF = timedelta(minutes=30)


class FakeSystem:
    def __init__(self, outputs):
        self.t, self.outputs, self.calls = MORNING, outputs, []

    def now(self):
        return self.t

    def run(self, cmd, timeout_s):
        self.calls.append(cmd)
        for key, (rc, out) in self.outputs.items():
            if key in " ".join(cmd):
                return CmdResult(rc, out)
        return CmdResult(-1, err="not found")


@pytest.fixture
def cfg(tmp_path):
    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "commitments.jsonl"),
        decisions_file=str(tmp_path / "decisions.jsonl"),
        work_file=str(tmp_path / "work.sqlite3"),
        reports=False,
        ntfy_enabled=True,
    )
    cfg.ntfy_topic = "made-up"
    return cfg


def _item(key, urgency=Urgency.NORMAL, source="github", **more):
    return Item(source, key, f"title {key}", urgency, **more)


def _ready(cfg, at=MORNING):
    sec = Secretary(cfg, State())
    assert not sec.nudge([_item("old")], at)["fire"]  # the first look only starts the clock
    return sec


def test_one_reminder_after_each_time_and_only_for_something_new(cfg):
    sec = _ready(cfg)
    a, b = _item("a"), _item("b")
    first = sec.nudge([a], MORNING + HALF)  # 08:30
    assert first["fire"] and first["count"] == 1
    sec.ack(first["batch"], MORNING + HALF)
    assert not sec.nudge([a, b], MORNING + 2 * HALF)["fire"]  # b waits for 21:00
    evening = MORNING + timedelta(hours=13)
    second = sec.nudge([a, b], evening)
    assert second["fire"] and second["count"] == 1 and "title b" in second["text"]
    sec.ack(second["batch"], evening)
    assert not sec.nudge([a, b], evening + timedelta(hours=11, minutes=30))["fire"]  # nothing new


def test_what_waits_for_the_owner_rings_and_what_is_good_to_know_does_not(cfg):
    sec = _ready(cfg)
    quiet = [_item("i", Urgency.INFO), _item("c", Urgency.INFO, "calendar")]
    assert not sec.nudge(quiet, MORNING + HALF)["fire"]
    sec = _ready(cfg)
    waits = [_item("D1-1", Urgency.INFO, "decision"), _item("W1-1", Urgency.INFO, "work")]
    res = sec.nudge(quiet + waits, MORNING + HALF)
    assert res["count"] == 2 and res["lists"] == ["W1-1"]
    sec = _ready(cfg)
    sec.state.carried["W1-1"] = MORNING.isoformat()  # its own push rang already
    assert sec.nudge(waits, MORNING + HALF)["count"] == 1


def test_a_missed_time_is_not_made_up_for_on_another_day(cfg):
    sec = _ready(cfg)
    day2 = MORNING + timedelta(days=1)  # the laptop slept over 08:30 and 21:00
    assert not sec.nudge([_item("a")], day2)["fire"]
    assert sec.nudge([_item("a")], day2 + HALF)["fire"]


def test_quiet_hours_put_it_off_until_they_end(cfg):
    cfg.brief_times = ["07:00"]
    cfg.quiet_start, cfg.quiet_end = "23:00", "08:00"
    start = MORNING - timedelta(hours=2)
    sec = _ready(cfg, start)
    assert not sec.nudge([_item("a")], start + timedelta(hours=1, minutes=30))["fire"]
    assert sec.nudge([_item("a")], MORNING)["fire"]


def test_a_reminder_that_never_rang_is_replaced_not_added(cfg):
    sec = _ready(cfg)
    first = sec.nudge([_item("a")], MORNING + HALF)
    second = sec.nudge([_item("a"), _item("b")], MORNING + timedelta(hours=13))
    assert second["count"] == 2 and list(sec.state.pending) == [second["batch"]]
    assert first["batch"] not in sec.state.pending


def test_with_the_reports_on_nothing_changes(cfg):
    cfg = replace(cfg, reports=True)
    sec = Secretary(cfg, State())
    for step in range(60):
        assert not sec.nudge([_item("a")], MORNING + step * HALF)["fire"]
    sec.cfg = replace(cfg, reports=False)  # turned off: the times before are not made up for
    assert not sec.nudge([_item("a")], MORNING + 60 * HALF)["fire"]


def _day(cfg, rng, delay):
    """A random day of checks that each take up to ``delay`` minutes to look around.
    Returns (interruptions, what was told too late)."""
    sec = Secretary(cfg, State(nudged=(MORNING - timedelta(hours=9)).isoformat()))
    things, told, rings = [], {}, 0
    now = MORNING - timedelta(hours=8)  # midnight
    end = now + timedelta(days=1)
    while now < end:
        for _ in range(rng.choice([0, 0, 0, 1, 2])):
            urgency = rng.choices(list(Urgency), [4, 4, 2, 1])[0]
            when = ""
            if rng.random() < 0.3:
                when = (now + timedelta(minutes=rng.randint(61, 1500))).isoformat()
            things.append((_item(f"k{len(things)}", urgency, when=when), now))
        items = [i for i, _ in things]
        for res in (sec.nudge(items, now), sec.checkin(items, now)):
            if res["fire"]:
                rings += 1
                for fp in sec.state.pending[res["batch"]]["fps"]:
                    told[fp] = now
                sec.ack(res["batch"], now)
        now += timedelta(minutes=30 + rng.uniform(0, delay))
    return rings, things, told


def test_the_daily_bound_of_theorem_3_holds_without_reports(cfg):
    bound = len(cfg.brief_times) + cfg.max_interrupts_per_day + cfg.max_critical_per_day
    assert bound == 7
    most = 0
    for seed in range(300):
        rings, _, _ = _day(cfg, random.Random(seed), delay=10)
        assert rings <= bound
        most = max(most, rings)
    assert most == bound  # the bound is reached, so this test can see it broken


def test_nothing_that_waited_is_told_after_it_was_due(cfg):
    """Held only while a reminder still comes before it is due (budgets large enough that
    only the timing rule holds things back; check-ins show all they have)."""
    cfg = replace(cfg, max_interrupts_per_day=99, max_critical_per_day=99, max_items_per_push=99)
    checked = 0
    for seed in range(800):
        _, things, told = _day(cfg, random.Random(seed), delay=25)
        for item, seen in things:
            if not item.when or item.urgency < Urgency.NORMAL:
                continue
            due = datetime.fromisoformat(item.when)
            day_end = MORNING + timedelta(hours=14, minutes=30)  # 22:30, before quiet hours
            if due > day_end or seen < MORNING:
                continue  # tomorrow's, or seen in quiet hours
            checked += 1
            assert told[item.fingerprint] <= due, item
    assert checked > 300


def test_prepared_work_is_ready_for_a_reminder_that_comes_before_it_is_due(cfg):
    due = datetime(2026, 12, 21, 0, 50, tzinfo=UTC)  # 08:50: the 08:30 check may be too late
    assert prep.prep_start(cfg, due)[1].hour == 21
    assert prep.prep_start(replace(cfg, reports=True), due)[1].hour == 8


# --- from the command line --------------------------------------------------------------


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(
        push, "SEND", lambda url, body, headers, wait: calls.append(json.loads(body)) or 200
    )
    return calls


def _search(cfg, title="換首頁照片"):
    cfg.github_enabled, cfg.github_login = True, "someone"
    row = {"html_url": "https://github.com/me/x/pull/1", "number": 1, "title": title}
    return FakeSystem(outputs={"search/issues": (0, json.dumps({"items": [row]}))})


def test_the_check_puts_it_on_the_panel_and_rings_without_a_model(cfg, sent):
    sys = _search(cfg)
    run(["checkin", "--notify"], sys, cfg)
    part = view.snapshot(cfg, sys.now())["outside"]
    assert part["ok"] and [i["text"] for i in part["items"]] == ["[等你審查] me/x#1 換首頁照片"]
    assert part["items"][0]["url"] == "https://github.com/me/x/pull/1"
    assert sent == []
    sys.t += HALF
    run(["checkin", "--notify"], sys, cfg)
    sys.t += timedelta(minutes=2)
    run(["checkin", "--notify"], sys, cfg)  # also sends what is owed
    assert [m["title"] for m in sent] == ["祕書：清單上有 1 件新的等你看"]
    assert "照片" not in json.dumps(sent, ensure_ascii=False)  # the content stays here
    assert not [c for c in sys.calls if "system" in c and "event" in c]  # no model was asked


def test_an_old_or_missing_look_is_said_not_shown_as_nothing(cfg):
    now = MORNING
    assert view.snapshot(cfg, now)["outside"] == {"ok": False, "items": [], "more": 0}
    outside.write(cfg, [_item("a")], now)
    assert view.snapshot(cfg, now + timedelta(hours=1))["outside"]["ok"] is True
    late = view.snapshot(cfg, now + timedelta(hours=3))["outside"]
    assert late["ok"] is False and len(late["items"]) == 1


def test_another_trouble_is_another_row_and_a_countdown_is_not(cfg):
    def ids(*items):
        outside.write(cfg, list(items), MORNING)
        return [r["id"] for r in outside.read(cfg, MORNING)[1]]

    failed = Item("platform", "backup", "每日備份失敗")
    assert ids(failed) != ids(Item("platform", "backup", "已經超過 3 天沒有備份"))
    soon = [Item("calendar", "e", f"[{n} 分鐘後] 牙醫", when="2026-12-21T10:00") for n in (50, 20)]
    assert ids(soon[0]) == ids(soon[1])
    assert ids(soon[0]) != ids(replace(soon[0], when="2026-12-21T11:00"))


def test_half_a_character_from_outside_does_not_stop_the_check(cfg):
    outside.write(
        cfg, [_item("m", source="mail", detail=""), Item("calendar", "x", "\ud800牙醫")], MORNING
    )
    rows = view.snapshot(cfg, MORNING)["outside"]["items"]
    assert len(rows) == 2 and json.dumps(rows, ensure_ascii=False).encode("utf-8")


def test_a_decision_left_open_for_weeks_rings_once(cfg):
    sec, rings = _ready(cfg), 0
    open_ = [_item("D1-1", Urgency.INFO, "decision")]
    for step in range(1, 48 * 40):
        now = MORNING + step * HALF
        res = sec.nudge(open_, now)
        if res["fire"]:
            rings += 1
            sec.ack(res["batch"], now)
        sec.checkin(open_, now)
    assert rings == 1


def test_everything_a_report_told_has_a_place_on_the_panel():
    elsewhere = {"budget": "quota", "commitment": "", "platform": "", "decision": "", "work": ""}
    for name in sources.COLLECTORS:
        source = {"budget": "quota", "backup": "platform", "private": "secretary"}.get(name, name)
        assert name in elsewhere or source in outside.SOURCES, name


def test_only_mail_that_matters_and_no_strange_address(cfg):
    mail = [_item("m1", Urgency.INFO, "mail"), _item("m2", Urgency.URGENT, "mail")]
    outside.write(cfg, [*mail, _item("x", url="javascript:alert(1)")], MORNING)
    rows = view.snapshot(cfg, MORNING)["outside"]["items"]
    assert [r["text"] for r in rows] == ["title m2", "title x"]
    assert rows[1]["url"] == ""


def test_one_setting_takes_the_three_jobs_away_and_brings_them_back(cfg, tmp_path):
    names = [name for name, _, _ in jobs.wanted(cfg)]
    listed = {"jobs": [{"id": f"j{n}", "name": name} for n, name in enumerate(names)]}
    listed["jobs"].append({"id": "mine", "name": "別的排程"})
    sys = FakeSystem(
        outputs={"automations list": (0, json.dumps(listed)), "automations remove": (0, "")}
    )
    code, _ = run(["jobs"], sys, cfg)
    removed = [c[-1] for c in sys.calls if "remove" in c]
    assert code == 0 and removed == ["j0", "j1", "j2"]
    assert not [c for c in sys.calls if "add" in c]
    sys = FakeSystem(outputs={"automations list": (0, '{"jobs": []}')})
    run(["jobs"], sys, replace(cfg, reports=True))
    assert len([c for c in sys.calls if "add" in c]) == 3
    path = tmp_path / "s.toml"
    path.write_text("[checkin]\nreports = false\n", encoding="utf-8")
    assert load_config(path).reports is False and SecretaryConfig().reports is True


def test_the_rules_speak_of_reports_only_when_there_are_any(cfg):
    cfg.prep_enabled = True
    text = orders.render(cfg)
    assert "晨報裡" not in text and "晚間收尾的「等你決定」" not in text
    assert "晨報裡逾期的事" in orders.render(replace(cfg, reports=True))
