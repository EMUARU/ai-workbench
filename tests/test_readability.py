"""Which vendors' quota can really be read, and the stop rule on top (#79, ADR 0017, 0022).

Expected values come from ADR 0017 ("two vendors without reliable quota data: advisory
only") and ADR 0003 ("a missing reading is unknown, never zero").
"""

from __future__ import annotations

import csv
import json
import math
import threading
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench import vendors
from ai_workbench.router import usage
from ai_workbench.router.__main__ import main as router_main
from ai_workbench.router.dispatch import (
    Context,
    Lane,
    ProviderRule,
    Quota,
    RouterConfig,
    build_context,
    choose,
    load_config,
    reroute_after_refusal,
)
from ai_workbench.router.hints import PerTurn, pick
from ai_workbench.router.readability import (
    RELIABLE,
    TOO_FEW,
    UNRELIABLE,
    advisory_reason,
    interval_min,
    main,
    measure,
    report,
)
from ai_workbench.secretary import cli, orders
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
CFG = RouterConfig()
OK, FAIL, MISSING = "ok", "fail", "missing"


def row(vendor, t, state=OK, window="weekly", source="openclaw", pct="30", reset=None, refresh=""):
    return {
        "note": "plan=plus" if state == OK and source == "openclaw" else "",
        "refresh": refresh,
        "date": t.isoformat(),
        "provider": vendor,
        "window": window,
        "purpose": "daily",
        "used_pct": pct if state == OK else "unverified",
        "reset_at": (reset or NOW + timedelta(days=3)).isoformat() if state == OK else "",
        "source": source if state == OK else "讀取失敗",
    }


def ledger(n=60, every=33, **states):
    """``n`` rounds ending now; each vendor gets one state, or a function of the index."""
    rows = []
    for i in range(n):
        t = NOW - timedelta(minutes=every * (n - 1 - i) + 1)
        for vendor, state in states.items():
            s = state(i) if callable(state) else state
            if s != MISSING:
                rows.append(row(vendor, t, s))
    return rows


def verdicts(rows, cfg=CFG, now=NOW):
    return {r.vendor: r.verdict for r in measure(rows, now, cfg)}


# --- what counts as read -----------------------------------------------------


def test_missing_and_failed_readings_are_not_read_79():
    got = verdicts(ledger(chatgpt=OK, claude=FAIL, muse=MISSING))
    assert got == {"chatgpt": RELIABLE, "claude": UNRELIABLE, "muse": UNRELIABLE}


@pytest.mark.parametrize(
    "bad",
    [
        {"used_pct": ""},
        {"used_pct": "nan"},
        {"used_pct": "inf"},
        {"used_pct": "-1"},
        {"used_pct": "101"},
        {"used_pct": "abc"},
        {"reset_at": (NOW - timedelta(days=5)).isoformat()},  # already past when it was read
        {"window": "5h"},  # the weekly window itself is missing
    ],
)
def test_a_bad_weekly_cell_is_not_read_79(bad):
    rows = ledger(chatgpt=OK, claude=OK)
    rows = [{**r, **bad} if r["provider"] == "claude" else r for r in rows]
    assert verdicts(rows)["claude"] == UNRELIABLE


def test_an_observed_zero_is_read_79():
    rows = [{**r, "used_pct": "0"} for r in ledger(chatgpt=OK)]
    assert verdicts(rows)["chatgpt"] == RELIABLE


def test_computer_off_is_nobodys_failure_79():
    rows = [r for i, r in enumerate(ledger(n=60, chatgpt=OK)) if not 10 < i < 35]
    chatgpt = measure(rows, NOW, CFG)[0]
    assert chatgpt.share == 1.0 and chatgpt.verdict == RELIABLE


def test_typed_in_readings_do_not_count_against_the_others_79():
    rows = ledger(n=60, chatgpt=OK, claude=OK, muse=OK)
    for i in range(30):
        rows.append(row("claude", NOW - timedelta(minutes=33 * i + 17), source="manual"))
    assert set(verdicts(rows).values()) == {RELIABLE}


@pytest.mark.parametrize("source", ["manual", "截圖"])
def test_a_typed_in_reading_does_not_repair_a_failed_one_79(tmp_path, source):
    """Found in review: 53 of 60 is unreliable and must stay so."""
    rows = ledger(n=60, chatgpt=OK, claude=lambda i: OK if i >= 7 else FAIL)
    path = tmp_path / "q.csv"
    failed_at = datetime.fromisoformat(rows[0]["date"])
    reset = (NOW + timedelta(days=3)).isoformat()
    usage.record_quota(
        path, failed_at + timedelta(minutes=5), "claude", "weekly", 30, reset, source
    )
    claude = measure(rows + usage._rows(path), NOW, CFG)[1]
    assert (claude.weekly, claude.rounds, claude.verdict) == (53, 60, UNRELIABLE)


@pytest.mark.parametrize("source", ["截圖", "Claude 用量卡", "openclaw"])
def test_older_typed_in_rows_without_a_mark_are_recognised_79(source):
    """Found in review: rows saved by earlier versions have any source and an empty note."""
    rows = ledger(n=60, chatgpt=OK, claude=lambda i: OK if i >= 7 else FAIL)
    typed = datetime.fromisoformat(rows[0]["date"]) + timedelta(minutes=5)
    old = {**row("claude", typed, source=source), "note": ""}
    old["date"] = typed.isoformat(timespec="minutes")
    assert usage.typed_in(old)
    claude = measure([*rows, old], NOW, CFG)[1]
    assert (claude.weekly, claude.rounds, claude.verdict) == (53, 60, UNRELIABLE)


def test_older_automatic_rows_are_not_taken_for_typed_in_79():
    seconds = {**row("muse", NOW, source="muse usage"), "date": "2027-01-20T11:59:08+00:00"}
    assert not usage.typed_in(seconds)
    assert not usage.typed_in(row("chatgpt", NOW)) and not usage.typed_in(row("muse", NOW, FAIL))


def test_two_refreshes_close_together_are_two_rounds_79():
    """Found in review: a ChatGPT-only and a Claude-only refresh 5 minutes apart."""
    rows = []
    for i in range(30):
        t = NOW - timedelta(minutes=33 * i + 6)
        rows.append(row("chatgpt", t, refresh=f"a{i}"))
        rows.append(row("claude", t + timedelta(minutes=5), refresh=f"b{i}"))
    got = {r.vendor: (r.weekly, r.rounds) for r in measure(rows, NOW, CFG)}
    assert got == {"chatgpt": (30, 60), "claude": (30, 60), "muse": (0, 60)}


def test_one_slow_refresh_is_one_round_79():
    rows = []
    for i in range(30):
        t = NOW - timedelta(minutes=66 * i + 30)
        rows.append(row("chatgpt", t, refresh=str(i)))
        rows.append(row("claude", t + timedelta(minutes=25), refresh=str(i)))
    assert [(r.weekly, r.rounds) for r in measure(rows, NOW, CFG)][:2] == [(30, 30)] * 2


def test_each_refresh_marks_its_rows_and_keeps_the_old_ones_79(tmp_path, monkeypatch):
    path = tmp_path / "q.csv"
    old = "date,provider,window,purpose,used_pct,reset_at,source,manual_minutes,note\n"
    path.write_text(old + "2027-01-19T10:00+00:00,claude,weekly,daily,5,,截圖,,x\n", "utf-8")
    monkeypatch.setattr(cli, "_ledgers", lambda cfg: (path, tmp_path / "s.csv"))
    monkeypatch.setattr(vendors.shutil, "which", lambda name: None)
    week = {"label": "Week", "usedPercent": 30, "resetAt": 1900000000000}
    out = json.dumps({"usage": {"providers": [{"provider": "openai", "windows": [week]}]}})
    system = SimpleNamespace(
        now=lambda: NOW, run=lambda c, t: SimpleNamespace(rc=0, out=out, err="", timed_out=False)
    )
    cfg = SecretaryConfig(state_dir=str(tmp_path))
    for _ in range(2):
        cli.refresh_usage(system, cfg)
    usage.record_quota(path, NOW, "claude", "weekly", 40)
    first, *auto, typed = usage._rows(path)
    assert first["source"] == "截圖" and first["note"] == "x" and not first["refresh"]
    assert {r["provider"] for r in auto} == {"chatgpt", "claude", "muse"}
    marks = [r["refresh"] for r in auto]
    assert all(marks) and len(set(marks)) == 2 and marks == sorted(marks, key=marks.index)
    assert usage.typed_in(first) and usage.typed_in(typed)
    assert not any(usage.typed_in(r) for r in auto)


def test_two_writers_adding_the_new_column_lose_nothing_79(tmp_path, monkeypatch):
    """Found in review: the slower one must not put its older copy over the other's rows."""
    path = tmp_path / "q.csv"
    old = "date,provider,window,purpose,used_pct,reset_at,source,manual_minutes,note\n"
    path.write_text(old + "2027-01-19T10:00+00:00,claude,weekly,daily,5,,截圖,,x\n", "utf-8")
    real = usage.os.replace

    def slow(src, dst):
        time.sleep(0.2)  # its copy is made: whatever others write now would be lost
        real(src, dst)

    monkeypatch.setattr(usage.os, "replace", slow)

    def write(i):
        time.sleep(0.05 * i)
        usage.record_readings(path, [row("claude", NOW, pct=str(i))], refresh=f"r{i}")

    threads = [threading.Thread(target=write, args=(i,)) for i in range(5)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    rows = usage._rows(path)
    assert rows[0]["source"] == "截圖"
    assert sorted(r["refresh"] for r in rows[1:]) == [f"r{i}" for i in range(5)]
    assert not list(tmp_path.glob("*.tmp"))


def test_adding_the_column_waits_for_a_reader_on_windows_79(tmp_path, monkeypatch):
    path = tmp_path / "q.csv"
    path.write_text("date,provider\n2027-01-19T10:00+00:00,claude\n", "utf-8")
    real, tries = usage.os.replace, []

    def busy(src, dst):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError
        real(src, dst)

    monkeypatch.setattr(usage.os, "replace", busy)
    usage.record_readings(path, [row("claude", NOW)], refresh="r")
    assert len(usage._rows(path)) == 2


@pytest.mark.parametrize("every", [1, 5, 10, 33])
def test_frequent_readings_stay_separate_rounds_79(every):
    rows = ledger(n=100, every=every, chatgpt=OK, claude=FAIL, muse=FAIL)
    assert [r.rounds for r in measure(rows, NOW, CFG)] == [100] * 3
    assert advisory_reason(rows, NOW, CFG)


def test_rows_with_a_wrong_time_count_as_missing_79():
    rows = ledger(chatgpt=OK)
    rows += [row("claude", NOW + timedelta(days=30)) for _ in range(60)]
    rows += [{**row("claude", NOW), "date": "?"} for _ in range(60)]
    assert verdicts(rows)["claude"] == UNRELIABLE


def test_the_90_percent_line_79():
    def share(good):
        return ledger(n=100, chatgpt=OK, claude=lambda i: OK if i < good else FAIL)

    cfg = replace(CFG, readable_days=7)
    assert verdicts(share(90), cfg)["claude"] == RELIABLE
    assert verdicts(share(89), cfg)["claude"] == UNRELIABLE


def test_api_and_local_accounts_have_no_quota_to_read_79():
    cfg = replace(
        CFG,
        routes={"chat": ["chatgpt", "claude-api", "local"]},
        providers={**CFG.providers, "claude-api": ProviderRule(kind="api")},
    )
    assert list(verdicts(ledger(chatgpt=OK), cfg)) == ["chatgpt"]


# --- the stop rule -----------------------------------------------------------


@pytest.mark.parametrize(
    ("claude", "muse", "advisory"),
    [(OK, OK, False), (FAIL, OK, False), (OK, MISSING, False), (FAIL, MISSING, True)],
)
def test_two_unreadable_vendors_mean_advisory_79(claude, muse, advisory):
    reason = advisory_reason(ledger(chatgpt=OK, claude=claude, muse=muse), NOW, CFG)
    assert bool(reason) is advisory


def test_too_little_data_does_not_trigger_the_rule_79():
    rows = ledger(n=23, chatgpt=OK, claude=FAIL, muse=FAIL)
    assert set(verdicts(rows).values()) == {TOO_FEW}
    assert advisory_reason(rows, NOW, CFG) == ""


def test_a_fixed_login_leaves_advisory_by_itself_79():
    rows = ledger(n=130, chatgpt=OK, muse=FAIL, claude=lambda i: OK if i >= 10 else FAIL)
    assert advisory_reason(rows, NOW, CFG) == ""


def test_owner_can_force_or_turn_off_advisory_79():
    good, bad = ledger(chatgpt=OK, claude=OK, muse=OK), ledger(chatgpt=OK)
    assert advisory_reason(good, NOW, replace(CFG, advisory="on"))
    assert advisory_reason(bad, NOW, replace(CFG, advisory="off")) == ""


# --- what advisory changes ---------------------------------------------------

KNOWN = {
    (v, w): Quota(20.0, reset_at=NOW + timedelta(days=3), read_at=NOW)
    for v in ("chatgpt", "claude", "muse")
    for w in ("weekly", "5h")
}
ADVISE = Context(now=NOW, advisory="Claude、Muse 的額度讀不穩，先只給建議")


def test_advisory_suggests_instead_of_dispatching_79():
    d = choose("chat", KNOWN, ctx=ADVISE)
    assert d.provider is None and not d.notify
    assert "ChatGPT" in d.options[0] and "現在就做" in d.options[0]
    assert ADVISE.advisory in d.line()


def test_owner_requests_still_go_through_79():
    assert choose("chat", KNOWN, ctx=ADVISE, direct=True).provider == "chatgpt"
    d = choose("chat", KNOWN, ctx=ADVISE, override=True)
    assert d.provider == "chatgpt" and d.override and d.notify


def test_always_advise_holds_without_a_context_79():
    cfg = replace(CFG, advisory="on")
    assert choose("chat", KNOWN, cfg).provider is None
    assert reroute_after_refusal("chat", "hello", ["claude"], KNOWN, {}, cfg).provider is None
    per_turn = PerTurn(True, {"chatgpt": "openai/m"})
    assert pick("chat", KNOWN, cfg, per_turn, Context(now=NOW)) is None


def test_a_local_override_is_not_an_exception_79():
    cfg = replace(CFG, routes={**CFG.routes, "chat": ["local"]})
    normal = choose("chat", KNOWN, cfg, ctx=Context(now=NOW), override=True)
    assert choose("chat", KNOWN, cfg, ctx=ADVISE, override=True) == normal


def test_refusal_reroute_and_paid_lane_are_only_suggested_79():
    lane = Lane("other", True, 5.0)
    d = reroute_after_refusal("chat", "hello", ["claude"], KNOWN, {}, ctx=ADVISE, lane=lane)
    assert d.provider is None and "ChatGPT" in d.options[0]
    d = reroute_after_refusal("chat", "hello", ["chatgpt"], {}, {}, ctx=ADVISE, lane=lane)
    assert d.provider is None and "other" in d.options[0]


def test_chat_keeps_its_model_while_advisory_79():
    per_turn = PerTurn(True, {"chatgpt": "openai/m"})
    assert pick("chat", KNOWN, CFG, per_turn, Context(now=NOW)) is not None
    assert pick("chat", KNOWN, CFG, per_turn, ADVISE) is None


pct = st.one_of(st.none(), st.floats(0, 100))


@settings(max_examples=300, deadline=None)
@given(
    used=st.fixed_dictionaries({k: pct for k in KNOWN}),
    auto=st.fixed_dictionaries({v: st.booleans() for v in ("chatgpt", "claude", "muse")}),
    task=st.sampled_from(["chat", "engineering", "hard", "private"]),
)
def test_advisory_only_takes_away_79(used, auto, task):
    """Never a cloud dispatch in the background; owner requests get the same account."""
    cfg = replace(
        CFG,
        providers={
            **{v: replace(CFG.providers[v], auto_dispatch=a) for v, a in auto.items()},
            "local": CFG.providers["local"],
        },
        routes={**CFG.routes, "hard": ["claude", "chatgpt", "local"]},
    )
    quotas = {k: replace(KNOWN[k], used_pct=u) for k, u in used.items()}
    free = Context(now=NOW)
    before, after = choose(task, quotas, cfg, ctx=free), choose(task, quotas, cfg, ctx=ADVISE)
    assert after.provider == ("local" if before.provider == "local" else None)
    owner = choose(task, quotas, cfg, ctx=free, direct=True)
    assert choose(task, quotas, cfg, ctx=ADVISE, direct=True) == owner


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(*[st.sampled_from([OK, FAIL, MISSING])] * 3), min_size=24, max_size=80))
def test_a_failure_never_improves_a_verdict_79(states):
    """Turning one good reading of a vendor into a missing one can only lower its share."""
    names = ("chatgpt", "claude", "muse")

    def rows(table):
        # A steady extra vendor keeps the rounds the same in both ledgers.
        out = ledger(n=len(table), steady=OK)
        for i, vendor in enumerate(names):
            out += ledger(n=len(table), **{vendor: lambda j, i=i: table[j][i]})
        return out

    first_good = next((j for j, s in enumerate(states) if s[1] == OK), None)
    if first_good is None:
        return
    worse = list(states)
    worse[first_good] = (states[first_good][0], MISSING, states[first_good][2])
    before = {r.vendor: r for r in measure(rows(states), NOW, CFG)}
    after = {r.vendor: r for r in measure(rows(worse), NOW, CFG)}
    assert after["claude"].weekly == before["claude"].weekly - 1
    assert after["chatgpt"] == before["chatgpt"] and after["muse"] == before["muse"]


# --- end to end ---------------------------------------------------------------


def _write(path, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=usage.QUOTA_FIELDS)
        w.writeheader()
        w.writerows(rows)


def _shift(rows):
    """The same ledger, ending at the real clock."""
    delta = datetime.now(UTC) - NOW
    for r in rows:
        for key in ("date", "reset_at"):
            if r[key]:
                r[key] = (datetime.fromisoformat(r[key]) + delta).isoformat()
    return rows


def test_command_line_advises_and_logs_the_owners_go_79(tmp_path, capsys):
    path = tmp_path / "quota-daily.csv"
    _write(path, _shift(ledger(chatgpt=OK, claude=FAIL, muse=FAIL)))
    assert build_context(path, datetime.now(UTC), CFG).advisory
    assert router_main(["chat", "--ledger", str(path)]) == 2
    assert "先只給建議" in capsys.readouterr().out
    assert not (tmp_path / "overrides.csv").exists()
    assert router_main(["chat", "--ledger", str(path), "--override"]) == 0
    refused = ["--refused-by", "claude", "--request", "hello"]
    assert router_main(["chat", "--ledger", str(path), *refused]) == 2
    assert router_main(["chat", "--ledger", str(path), *refused, "--override"]) == 0
    assert len((tmp_path / "overrides.csv").read_text(encoding="utf-8").splitlines()) == 3
    assert main(["--ledger", str(path)]) == 0
    out = capsys.readouterr().out
    assert "ChatGPT：讀得穩" in out and "Claude：讀不穩" in out and "只給建議" in out
    assert main(["--ledger", str(tmp_path / "none.csv")]) == 3


def test_settings_79(tmp_path):
    path = tmp_path / "router.toml"
    path.write_text(
        '[dispatch]\nadvisory = "on"\n[readability]\ndays = 7\nmin_share = 0.8\n'
        "min_rounds = 10\nmax_unreliable = 3\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert (cfg.advisory, cfg.readable_days, cfg.readable_min_share) == ("on", 7, 0.8)
    assert (cfg.readable_min_rounds, cfg.max_unreliable) == (10, 3)
    for bad in ("advisory = true", 'advisory = "maybe"'):
        path.write_text(f"[dispatch]\n{bad}\n", encoding="utf-8")
        with pytest.raises(ValueError, match="advisory"):
            load_config(path)


# --- the gap between two readings --------------------------------------------


def test_report_names_the_gap_between_readings_79():
    assert interval_min(ledger(every=66, chatgpt=OK), NOW, 3) == 66
    assert "9% 的時間沒有可用讀數" in report(ledger(every=66, chatgpt=OK), NOW, CFG)
    assert "沒有可用讀數" not in report(ledger(every=33, chatgpt=OK), NOW, CFG)


def test_standing_orders_state_the_real_interval_79():
    assert "每 45 分鐘自動讀一次" in orders.render(SecretaryConfig(usage_refresh_min=45))
    assert "自動讀取已關閉" in orders.render(SecretaryConfig(usage_refresh_min=0))


def test_default_refresh_leaves_no_gap_79():
    """The watcher wakes every I minutes plus w minutes of work, and reads when R have
    passed: readings are P * ceil(R / P) apart, P = I + w. That must stay under the
    staleness limit for every work time up to 25 minutes (3 to 4 measured)."""
    cfg = SecretaryConfig()
    for w in range(1, 26):
        period = cfg.interval_min + w
        assert period * math.ceil(cfg.usage_refresh_min / period) < CFG.stale_hours * 60


def test_an_automatic_reading_cannot_be_written_without_its_refresh_id_79(tmp_path):
    path = tmp_path / "quota.csv"
    with pytest.raises(TypeError, match="refresh"):
        usage.record_readings(path, [row("claude", NOW)])
    with pytest.raises(TypeError, match="refresh"):
        usage.failed_reading(path, "claude", NOW, "timeout")
    assert not path.exists()
