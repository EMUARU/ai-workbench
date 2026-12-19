"""Interruption cap (ADR 0020; docs/proofs/service-team.md §3, theorem 3).

Unasked check-ins per local day: at most ``max_interrupts_per_day`` (D) plus
``max_critical_per_day`` (C) for batches with a critical item; quiet hours at most C.
Only critical, urgent, or "too late for the next brief" items interrupt; a plain
NORMAL item waits for the brief. What is held back stays untold, so the next brief
carries it: nothing is dropped.
"""

import random
from datetime import UTC, datetime, timedelta

from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.engine import Secretary, State
from ai_workbench.secretary.model import Item, Urgency

DAY = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)  # 08:00 Taipei


def _cfg(tmp_path, d=3, c=2):
    return SecretaryConfig(
        state_dir=str(tmp_path), max_interrupts_per_day=d, max_critical_per_day=c
    )


def _run_day(sec, rng, start, half_hours=48):
    fired = quiet_fired = 0
    held = set()
    for step in range(half_hours):
        now = start + timedelta(minutes=30 * step)
        urg = rng.choices(list(Urgency), [4, 4, 2, 1])[0]
        items = [Item("github", f"{start.date()}-{step}", f"t{step}", urg)]
        res = sec.checkin(items, now)
        if res["fire"]:
            sec.ack(res["batch"], now)
            fired += 1
            quiet_fired += res["quiet"]
        elif urg >= Urgency.NORMAL:
            held.add(items[0].fingerprint)
    return fired, quiet_fired, held


def test_a_day_never_has_more_than_d_plus_c_check_ins(tmp_path):
    cfg = _cfg(tmp_path)
    for seed in range(200):
        sec = Secretary(cfg, State())
        midnight = DAY - timedelta(hours=8)  # one whole local day, quiet hours included
        fired, quiet_fired, _ = _run_day(sec, random.Random(seed), midnight)
        assert fired <= 3 + 2, seed
        assert quiet_fired <= 2, seed


def test_held_items_are_not_marked_told_so_the_brief_carries_them(tmp_path):
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    first = sec.checkin([Item("github", "a", "a", Urgency.URGENT)], DAY + timedelta(hours=4))
    sec.ack(first["batch"], DAY)
    second = sec.checkin([Item("github", "b", "b", Urgency.URGENT)], DAY + timedelta(hours=5))
    assert second["fire"] is False and second["held"] == 1
    brief = sec.brief([Item("github", "b", "b", Urgency.URGENT)], DAY + timedelta(hours=13))
    assert "b" in brief["markdown"] and brief["count"] == 1


def test_critical_has_its_own_budget_and_uses_the_normal_one_when_spent(tmp_path):
    cfg = _cfg(tmp_path, d=1, c=1)
    sec = Secretary(cfg, State())
    noon = DAY + timedelta(hours=4)

    def fire(key, urg, t):
        res = sec.checkin([Item("mail", key, key, urg)], noon + timedelta(minutes=t))
        if res["fire"]:
            sec.ack(res["batch"], noon)
        return res["fire"]

    assert fire("c1", Urgency.CRITICAL, 0)  # critical budget
    assert fire("c2", Urgency.CRITICAL, 30)  # falls back to the normal budget
    assert not fire("n1", Urgency.URGENT, 60)  # both spent
    assert not fire("c3", Urgency.CRITICAL, 90)


def test_unacked_batches_count_so_a_failed_ack_cannot_exceed_the_cap(tmp_path):
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    noon = DAY + timedelta(hours=4)
    assert sec.checkin([Item("github", "a", "a", Urgency.URGENT)], noon)["fire"]
    later = noon + timedelta(minutes=10)
    assert not sec.checkin([Item("github", "b", "b", Urgency.URGENT)], later)["fire"]


def test_the_budget_resets_at_local_midnight(tmp_path):
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    noon = DAY + timedelta(hours=4)
    sec.ack(sec.checkin([Item("github", "a", "a", Urgency.URGENT)], noon)["batch"], noon)
    assert not sec.checkin([Item("github", "b", "b", Urgency.URGENT)], noon)["fire"]
    next_day = noon + timedelta(days=1)
    assert sec.checkin([Item("github", "b", "b", Urgency.URGENT)], next_day)["fire"]


def test_zero_means_no_cap(tmp_path):
    cfg = _cfg(tmp_path, d=0, c=0)
    sec = Secretary(cfg, State())
    fired, _, _ = _run_day(sec, random.Random(1), DAY)
    assert fired > 5


def test_defaults_and_config(tmp_path):
    assert (SecretaryConfig().max_interrupts_per_day, SecretaryConfig().max_critical_per_day) == (
        3,
        2,
    )
    path = tmp_path / "s.toml"
    path.write_text(
        "[checkin]\nmax_interrupts_per_day = 5\nmax_critical_per_day = 1\n", encoding="utf-8"
    )
    cfg = load_config(path)
    assert (cfg.max_interrupts_per_day, cfg.max_critical_per_day) == (5, 1)


def test_state_with_counts_survives_a_round_trip(tmp_path):
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    noon = DAY + timedelta(hours=4)
    sec.ack(sec.checkin([Item("github", "a", "a", Urgency.URGENT)], noon)["batch"], noon)
    sec.state.save(tmp_path / "s.json")
    again = Secretary(cfg, State.load(tmp_path / "s.json"))
    assert not again.checkin([Item("github", "b", "b", Urgency.URGENT)], noon)["fire"]


def test_something_that_would_be_too_late_for_the_next_brief_spends_the_critical_budget(
    tmp_path,
):
    """An interview at 18:30 cannot wait for the 21:00 brief, even with D spent."""
    cfg = _cfg(tmp_path, d=1, c=1)
    sec = Secretary(cfg, State())
    noon = DAY + timedelta(hours=4)
    sec.ack(sec.checkin([Item("github", "a", "a", Urgency.URGENT)], noon)["batch"], noon)
    at_1730 = DAY + timedelta(hours=9, minutes=30)
    soon = (at_1730 + timedelta(hours=1)).isoformat()
    interview = Item("calendar", "i", "面試", Urgency.NORMAL, when=soon)
    res = sec.checkin([interview], at_1730)
    assert res["fire"] and res["count"] == 1
    later = (at_1730 + timedelta(hours=5)).isoformat()  # after the 21:00 brief: can wait
    res = sec.checkin([Item("calendar", "j", "明天開會", Urgency.NORMAL, when=later)], at_1730)
    assert not res["fire"]


def test_next_brief_time(tmp_path):
    from ai_workbench.secretary.engine import next_brief

    cfg = _cfg(tmp_path)
    assert next_brief(cfg, DAY).isoformat() == "2026-12-21T08:30:00+08:00"
    at_2130 = DAY + timedelta(hours=13, minutes=30)
    assert next_brief(cfg, at_2130).isoformat() == "2026-12-22T08:30:00+08:00"


def test_a_plain_normal_item_waits_for_the_brief(tmp_path):
    sec = Secretary(_cfg(tmp_path), State())
    noon = DAY + timedelta(hours=4)
    res = sec.checkin([Item("github", "pr", "PR 等你審查", Urgency.NORMAL)], noon)
    assert res["fire"] is False and res["held"] == 1
    with_urgent = [
        Item("github", "pr", "PR 等你審查", Urgency.NORMAL),
        Item("github", "ci", "main CI 失敗", Urgency.URGENT),
    ]
    res = sec.checkin(with_urgent, noon)
    assert res["fire"] and res["count"] == 2  # rides along, no extra interruption


# --- Codex review (PR #100) ---------------------------------------------------------

NOON = DAY + timedelta(hours=4)


def test_expired_pending_does_not_refund_budget(tmp_path):
    """F1: the charge is made when the check-in is issued, never given back."""
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    item = Item("github", "a", "urgent", Urgency.URGENT)
    assert sec.checkin([item], NOON)["fire"]
    later = NOON + timedelta(minutes=cfg.ack_timeout_min + 1)
    assert not sec.checkin([item], later)["fire"]
    assert item.fingerprint not in sec.state.told
    assert not sec.checkin([Item("github", "b", "b", Urgency.URGENT)], later)["fire"]
    sec.brief([], later)  # a brief expiring pending batches gives nothing back either
    assert not sec.checkin([Item("github", "c", "c", Urgency.URGENT)], later)["fire"]
    assert sec.checkin([item], NOON + timedelta(days=1))["fire"]


def test_quiet_hours_never_exceed_c_even_without_acks(tmp_path):
    cfg = _cfg(tmp_path, d=3, c=1)
    sec = Secretary(cfg, State())
    night = DAY - timedelta(hours=6)  # 02:00
    fired = 0
    for step in range(10):
        now = night + timedelta(minutes=95 * step % 300)
        crit = Item("mail", f"c{step}", "付款失敗", Urgency.CRITICAL)
        fired += sec.checkin([crit], now)["fire"]
    assert fired == 1


def test_batches_in_the_same_second_have_their_own_ids(tmp_path):
    """F2."""
    cfg = _cfg(tmp_path, d=2, c=0)
    sec = Secretary(cfg, State())
    res = [sec.checkin([Item("github", k, k, Urgency.URGENT)], NOON) for k in "abc"]
    assert [r["fire"] for r in res] == [True, True, False]
    assert res[0]["batch"] != res[1]["batch"]


def test_something_soon_fires_in_quiet_hours_on_the_critical_budget(tmp_path):
    """F3: a 07:00 meeting at 06:00 cannot wait for the 08:30 brief."""
    cfg = _cfg(tmp_path, d=3, c=1)
    sec = Secretary(cfg, State())
    six = DAY - timedelta(hours=2)
    meeting = Item(
        "calendar", "m", "會議", Urgency.NORMAL, when=(six + timedelta(hours=1)).isoformat()
    )
    res = sec.checkin([meeting], six)
    assert res["fire"] and res["count"] == 1
    other = Item(
        "calendar", "n", "另一個會", Urgency.NORMAL, when=(six + timedelta(hours=1)).isoformat()
    )
    assert not sec.checkin([other], six)["fire"]  # C spent; quiet hours cannot borrow D


def test_the_item_that_pays_for_the_check_in_is_always_shown(tmp_path):
    """F4: with one item per push, the qualifying item wins over a mere rider."""
    cfg = _cfg(tmp_path, d=0, c=1)
    cfg.max_items_per_push = 1
    sec = Secretary(cfg, State())
    soon = (NOON + timedelta(hours=1)).isoformat()
    items = [
        Item("github", "ci", "CI 失敗", Urgency.URGENT),
        Item("calendar", "i", "面試", Urgency.NORMAL, when=soon),
    ]
    res = sec.checkin(items, NOON)
    assert res["fire"] and "面試" in res["message"] and "CI 失敗" not in res["message"]


def test_a_brief_only_marks_told_what_it_shows(tmp_path):
    """F5: an item past the per-source cut is not acknowledged."""
    cfg = _cfg(tmp_path)
    sec = Secretary(cfg, State())
    items = [Item("github", f"pr{n}", f"PR {n:02d}", Urgency.NORMAL) for n in range(20)]
    b = sec.brief(items, NOON)
    sec.ack(b["batch"], NOON)
    untold = [i for i in items if i.fingerprint not in sec.state.told]
    assert len(untold) == 5


def test_old_state_files_still_count(tmp_path):
    """F10: a pending check-in from before this change is charged to its day."""
    cfg = _cfg(tmp_path, d=1, c=0)
    old = State(pending={"checkin-20261221-110000": {"at": NOON.isoformat(), "fps": ["x"]}})
    sec = Secretary(cfg, old)
    assert not sec.checkin([Item("github", "a", "a", Urgency.URGENT)], NOON)["fire"]


def test_brief_times_are_sorted_as_times_and_validated(tmp_path):
    from ai_workbench.secretary.engine import next_brief

    cfg = _cfg(tmp_path)
    cfg.brief_times = ["21:00", "08:30"]
    assert next_brief(cfg, DAY - timedelta(hours=1)).strftime("%H:%M") == "08:30"


def test_old_day_counters_are_pruned(tmp_path):
    cfg = _cfg(tmp_path)
    state = State(fired={"2026-11-01": {"normal": 3}})
    Secretary(cfg, state).checkin([], NOON)
    assert "2026-11-01" not in state.fired


def test_a_check_in_that_never_left_is_given_back(tmp_path):
    """OpenClaw refused it: nobody was interrupted, so the charge is returned."""
    cfg = _cfg(tmp_path, d=1, c=0)
    sec = Secretary(cfg, State())
    res = sec.checkin([Item("github", "a", "a", Urgency.URGENT)], NOON)
    sec.withdraw(res["batch"], NOON)
    assert sec.checkin([Item("github", "a", "a", Urgency.URGENT)], NOON)["fire"]


def test_cli_check_in_and_ack_share_the_state_safely(tmp_path):
    import threading

    from ai_workbench.secretary.cli import run
    from ai_workbench.secretary.engine import State as S

    cfg = _cfg(tmp_path, d=0, c=0)
    cfg.github_enabled = False
    cfg.quota_ledger = str(tmp_path / "ledger" / "q.csv")
    path = tmp_path / "state.json"
    S(pending={f"b{n}": {"at": NOON.isoformat(), "fps": [f"f{n}"]} for n in range(8)}).save(path)

    class Sys:
        def now(self):
            return NOON

        def run(self, cmd, timeout_s):
            from ai_workbench.doctor.system import CmdResult

            return CmdResult(-1)

    threads = [threading.Thread(target=run, args=(["ack", f"b{n}"], Sys(), cfg)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(S.load(path).told) == 8
