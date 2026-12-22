"""Per-turn route hints (#88): what ``router.hints`` may write for the chat plugin.

Expected values come from docs/router-per-turn.md, properties 1-6.
"""

from __future__ import annotations

import functools
import json
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.filelock import locked
from ai_workbench.router import hints, usage
from ai_workbench.router.dispatch import (
    FIVE_HOUR_FULL_PCT,
    Context,
    ProviderRule,
    Quota,
    RouterConfig,
    choose,
    latest_quota,
    load_config,
)
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)
READ = NOW - timedelta(minutes=10)
RESET = NOW + timedelta(days=3)
WEEK = timedelta(days=7)
MODELS = {"chatgpt": "openai/gpt-x", "claude": "anthropic/claude-x"}
PER_TURN = hints.PerTurn(True, MODELS, {"main": "chat", "private": "private"})
TOML = """
[per_turn]
enabled = true
[per_turn.models]
chatgpt = "openai/gpt-x"
claude = "anthropic/claude-x"
[per_turn.agents]
main = "chat"
private = "private"
"""


def q(used, reset=RESET, read=READ):
    return Quota(used, "" if used is not None else "讀數未驗證", reset, read)


def weekly(**used):
    return {(name, "weekly"): q(pct) for name, pct in used.items()}


def pick(quotas, cfg=None, task="chat", per_turn=PER_TURN):
    return hints.pick(task, quotas, cfg or RouterConfig(), per_turn, Context(now=NOW))


# --- which account a chat turn gets ---------------------------------------------------


def test_first_account_in_the_route_while_it_is_under_the_platform_line():
    h = pick(weekly(chatgpt=10, claude=10))
    assert (h.account, h.model) == ("chatgpt", "openai/gpt-x")


def test_moves_to_claude_when_chatgpt_passes_its_line():
    # ChatGPT: 70 - 20 reserve = 50. Claude has used 10% with 4 of 7 days gone.
    assert pick(weekly(chatgpt=55, claude=10)).account == "claude"


def test_owner_chat_may_use_the_reserve_when_no_account_is_under_its_line():
    # The reserve is kept *for* the owner, so the owner's own chat is what may use it.
    assert pick(weekly(chatgpt=60, claude=69)).account == "chatgpt"


def test_automatic_choice_stops_at_the_stop_threshold():
    """GPT review of #113, item 3: the 70% stop rule also holds for chat."""
    assert pick(weekly(chatgpt=80, claude=69)).account == "claude"
    assert pick(weekly(chatgpt=70, claude=90)) is None


def test_owner_can_let_chat_go_past_the_stop_threshold():
    past = replace(PER_TURN, allow_past_stop=True)
    assert pick(weekly(chatgpt=80, claude=90), per_turn=past).account == "chatgpt"
    assert pick(weekly(chatgpt=100, claude=100), per_turn=past) is None


def test_hint_ends_when_a_five_hour_reading_it_used_gets_stale():
    """GPT review of #113, item 5."""
    old = NOW - timedelta(minutes=50)
    quotas = weekly(chatgpt=10) | {("chatgpt", "5h"): q(10, read=old)}
    assert pick(quotas).valid_until == NOW + timedelta(minutes=10)
    # Same when the reading is what ruled out the account before it in the route.
    quotas = weekly(chatgpt=10, claude=10) | {("chatgpt", "5h"): q(99, read=old)}
    h = pick(quotas)
    assert (h.account, h.valid_until) == ("claude", NOW + timedelta(minutes=10))


def test_an_account_later_in_the_route_does_not_shorten_the_hint():
    quotas = weekly(chatgpt=10) | {("claude", "weekly"): q(10, read=NOW - timedelta(minutes=59))}
    assert pick(quotas).valid_until == NOW + timedelta(minutes=50)


def test_full_five_hour_window_moves_the_chat_even_into_the_reserve():
    quotas = weekly(chatgpt=20, claude=69) | {
        ("chatgpt", "5h"): q(99, NOW + timedelta(minutes=30)),
        ("claude", "5h"): q(10, NOW + timedelta(hours=2)),
    }
    h = pick(quotas)
    assert h.account == "claude"
    # ... and only until ChatGPT's window opens again.
    assert h.valid_until == NOW + timedelta(minutes=30)


def test_unknown_reading_never_changes_the_model():
    assert pick(weekly(chatgpt=None, claude=None)) is None
    assert pick({}) is None
    assert pick(weekly(chatgpt=100, claude=None)) is None


def test_account_without_a_model_is_never_picked():
    only_gpt = replace(PER_TURN, models={"chatgpt": "openai/gpt-x"})
    assert pick(weekly(chatgpt=55, claude=10), per_turn=only_gpt).account == "chatgpt"


def test_private_local_only_never_gets_a_cloud_hint():
    cfg = RouterConfig(private_local_only=True)
    assert pick(weekly(chatgpt=10, claude=10), cfg, "private") is None


def test_future_dated_reading_does_not_extend_the_hint():
    quotas = {("chatgpt", "weekly"): q(10, read=NOW + timedelta(hours=9))}
    assert pick(quotas).valid_until == NOW + timedelta(hours=1)


# --- invariants over generated input --------------------------------------------------

pct = st.one_of(st.none(), st.floats(0, 100, allow_nan=False))
ages = st.floats(0, 0.999).map(lambda h: NOW - timedelta(hours=h))
resets = st.one_of(st.none(), st.floats(0.01, 168).map(lambda h: NOW + timedelta(hours=h)))
reading = st.builds(q, pct, resets, ages)


@st.composite
def worlds(draw):
    names = ["chatgpt", "claude", "muse"]
    quotas = {}
    for name in names:
        for window in ("weekly", "5h"):
            if draw(st.booleans()):
                quotas[(name, window)] = draw(reading)
    providers = {
        n: ProviderRule(
            auto_dispatch=draw(st.booleans()),
            pace=draw(st.booleans()),
            reserve_pct=draw(st.sampled_from([0.0, 20.0, 60.0])),
            tier=draw(st.sampled_from(["strong", "standard"])),
        )
        for n in names
    }
    order = draw(st.permutations(names))
    cfg = RouterConfig(routes={"chat": list(order), "private": list(order)}, providers=providers)
    models = {n: f"v/{n}" for n in draw(st.sets(st.sampled_from(names)))}
    return quotas, cfg, hints.PerTurn(True, models, {"main": "chat"}, draw(st.booleans()))


@settings(max_examples=600, deadline=None)
@given(worlds())
def test_hint_invariants(world):
    quotas, cfg, per_turn = world
    h = pick(quotas, cfg, per_turn=per_turn)

    def usable(name):
        week, five = quotas.get((name, "weekly")), quotas.get((name, "5h"))
        return (
            name in per_turn.models
            and week is not None
            and week.used_pct is not None
            and week.used_pct < (100 if per_turn.allow_past_stop else 70)
            and not (five and five.used_pct is not None and five.used_pct >= FIVE_HOUR_FULL_PCT)
        )

    # A hint exists exactly when some listed account has a known, unfinished quota.
    assert (h is not None) == any(usable(n) for n in cfg.providers)
    if h is None:
        return
    assert usable(h.account)
    week = quotas[(h.account, "weekly")]
    assert NOW < h.valid_until <= week.read_at + timedelta(hours=cfg.stale_hours)
    assert week.reset_at is None or h.valid_until <= week.reset_at


# --- settings -------------------------------------------------------------------------


def _write(tmp_path, text):
    path = tmp_path / "router.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_off_unless_turned_on(tmp_path):
    path = _write(tmp_path, "[dispatch]\nstale_hours = 1\n")
    assert hints.load_per_turn(path, load_config(path)) == hints.PerTurn()
    assert hints.PerTurn().enabled is False


def test_template_loads_and_is_off():
    from pathlib import Path

    path = Path(__file__).parents[1] / "config/templates/router.example.toml"
    assert hints.load_per_turn(path, load_config(path)).enabled is False


@pytest.mark.parametrize(
    "bad",
    [
        '[per_turn]\nenabled = "true"',
        "per_turn = 3",
        '[per_turn.models]\nchatgpt = "gpt-x"',  # no provider part
        "[per_turn.models]\nchatgpt = 5",
        '[per_turn.models]\nnobody = "x/y"',  # no such account
        '[per_turn.models]\nlocal = "ollama/x"',  # no quota reading, so nothing to route on
        '[accounts.pay]\nkind = "api"\nmonthly_cap_usd = 5\n[per_turn.models]\npay = "x/y"',
        '[accounts.low]\n[lanes.low_restriction]\nprovider = "low"\n[per_turn.models]\nlow = "x/y"',
        '[per_turn.agents]\nmain = "nonsense"',
        # GPT review of #113, item 1: the private agent only ever follows the private route
        '[per_turn.agents]\nprivate = "chat"',
        # item 2: the readings of one vendor must never send chat to another
        '[per_turn.models]\nchatgpt = "anthropic/claude-x"',
        '[per_turn.models]\nmuse = "meta/m"',  # which provider it is was not said
        '[per_turn.models]\nmuse = "openai/m"\n[per_turn.providers]\nmuse = "openai"',
        '[per_turn.models]\nchatgpt = "x/a"\nclaude = "x/b"\n'
        '[per_turn.providers]\nchatgpt = "x"\nclaude = "x"',
        '[per_turn]\nallow_past_stop = "yes"',
        '[per_turn.agents]\nmain = "review"',  # a review needs an author
        "[per_turn]\nenable = true",  # typo
    ],
)
def test_bad_settings_are_errors(tmp_path, bad):
    path = _write(tmp_path, bad)
    with pytest.raises(ValueError):
        hints.load_per_turn(path, load_config(path))


def test_a_provider_can_be_named_for_any_account(tmp_path):
    path = _write(
        tmp_path, '[per_turn.models]\nmuse = "meta/m"\n[per_turn.providers]\nmuse = "meta"'
    )
    assert hints.load_per_turn(path, load_config(path)).models == {"muse": "meta/m"}


def test_settings_saved_with_a_bom_still_load(tmp_path):
    path = tmp_path / "router.toml"
    path.write_text(TOML, encoding="utf-8-sig")
    assert hints.load_per_turn(path, load_config(path)).enabled is True


# --- the file -------------------------------------------------------------------------


def _ledger(tmp_path, *rows):
    path = tmp_path / "quota-daily.csv"
    head = "date,provider,window,purpose,used_pct,reset_at,note\n"
    path.write_text(head + "".join(f"{r}\n" for r in rows), encoding="utf-8")
    return path


def _row(provider, used, window="weekly"):
    return f"{READ.isoformat()},{provider},{window},daily,{used},{RESET.isoformat()},"


def test_latest_quota_keeps_the_reading_time():
    rows = [{"date": READ.isoformat(), "provider": "claude", "window": "weekly", "used_pct": "5"}]
    assert latest_quota(rows, NOW, 1)[("claude", "weekly")].read_at == READ


def _rows(*items, window="weekly"):
    return [
        {
            "date": t if isinstance(t, str) else t.isoformat(),
            "provider": "chatgpt",
            "window": window,
            "used_pct": pct,
        }
        for t, pct in items
    ]


AHEAD = NOW + timedelta(minutes=7)


@pytest.mark.parametrize("when", [AHEAD, "2026-13-45", ""])
@pytest.mark.parametrize("window", ["weekly", "5h"])
def test_a_reading_with_a_wrong_time_blocks_its_window(when, window):
    """Second GPT review of #113, N1: "used up" must not vanish because its date is wrong."""
    rows = _rows((READ, "10")) + _rows((READ, "10"), (when, "100"), window=window)
    quotas = latest_quota(rows, NOW, 1)
    assert quotas[("chatgpt", window)].used_pct is None
    assert choose("engineering", quotas, ctx=Context(now=NOW)).provider is None
    assert pick(quotas) is None


def test_a_later_good_reading_ends_the_block():
    rows = _rows((READ, "10"), (AHEAD, "100"), (NOW, "12"))
    assert latest_quota(rows, NOW, 1)[("chatgpt", "weekly")].used_pct == 12


def test_a_wrong_time_does_not_become_right_when_the_clock_gets_there():
    rows = _rows((READ, "90"), (AHEAD, "5"), (NOW, "91"))
    later = AHEAD + timedelta(minutes=1)
    assert latest_quota(rows, later, 1)[("chatgpt", "weekly")].used_pct is None
    rows += _rows((later, "92"))
    assert latest_quota(rows, later, 1)[("chatgpt", "weekly")].used_pct == 92


def test_a_row_ahead_of_the_clock_cannot_hide_a_later_used_up_row():
    """Third GPT review of #113, N5: 4 minutes apart, so inside the clock tolerance."""
    rows = _rows((NOW + timedelta(minutes=7), "5"), (NOW + timedelta(minutes=3), "100"))
    for minutes in (3, 7, 20):
        now = NOW + timedelta(minutes=minutes)
        quotas = latest_quota(rows, now, 1)
        assert choose("engineering", quotas, ctx=Context(now=now)).provider is None, minutes


def test_readings_in_the_same_minute_follow_the_ledger_order():
    # A failed read is written with seconds, a good one only with minutes.
    written = NOW.isoformat(timespec="minutes")
    rows = _rows((NOW + timedelta(seconds=50), "unverified"), (written, "12"))
    now = NOW + timedelta(minutes=1)
    assert latest_quota(rows, now, 1)[("chatgpt", "weekly")].used_pct == 12


FULL = {"weekly": "100", "5h": "99"}


def _used_up_then(window, when, reset=None, now=NOW):
    rows = _rows((READ, FULL[window]), (when, "5"), window=window)
    if reset is not None:
        for row in rows:
            row["reset_at"] = reset.isoformat()
    other = [r | {"provider": "claude"} for r in _rows((READ, "10"))]
    if window == "5h":
        other += _rows((READ, "10"))
    return latest_quota(rows + other, now, 1)


@pytest.mark.parametrize("window", ["weekly", "5h"])
@pytest.mark.parametrize("when", ["garbage", READ - timedelta(minutes=10), NOW + WEEK])
@pytest.mark.parametrize("how", ["direct", "override"])
def test_a_wrong_time_does_not_soften_a_known_hard_limit(window, when, how):
    """N6: "used up" still stops the owner's direct request, as it does on its own."""
    quotas = _used_up_then(window, when)
    ctx = Context(now=NOW)
    assert choose("chat", quotas, ctx=ctx, **{how: True}).provider == "claude"


def test_a_used_up_row_with_a_wrong_time_holds_until_its_reset():
    rows = _rows((READ, "10"), ("garbage", "100"))
    rows[1]["reset_at"] = RESET.isoformat()
    ctx = Context(now=NOW)
    only = RouterConfig(routes={"chat": ["chatgpt"]})
    assert choose("chat", latest_quota(rows, NOW, 1), only, ctx=ctx, direct=True).provider is None


def test_doubt_without_a_used_up_row_does_not_hold_back_the_owner():
    quotas = latest_quota(_rows((READ, "10"), ("garbage", "20")), NOW, 1)
    ctx = Context(now=NOW)
    assert choose("engineering", quotas, ctx=ctx).provider is None
    assert choose("engineering", quotas, ctx=ctx, direct=True).provider == "chatgpt"


@pytest.mark.parametrize("window", ["weekly", "5h"])
def test_the_clock_catching_up_does_not_drop_a_used_up_row(window):
    """Fourth GPT review of #113, N9: same ledger, only the clock moves."""
    minute = timedelta(minutes=1)
    rows = _rows((NOW, FULL[window]), (NOW + 7 * minute, "5"), (NOW - minute, "10"), window=window)
    only = RouterConfig(routes={"chat": ["chatgpt"]})
    for m in (0, 2, 7, 30, 59):
        now = NOW + timedelta(minutes=m)
        quotas = latest_quota(rows, now, 1)
        for direct in (False, True):
            d = choose("chat", quotas, only, ctx=Context(now=now), direct=direct)
            assert d.provider is None, (m, direct)


def test_a_settled_later_reading_replaces_a_used_up_row():
    rows = _rows((READ, "100"), (NOW, "12"), ("garbage", "13"))
    quotas = latest_quota(rows, NOW, 1)
    assert quotas[("chatgpt", "weekly")].bad_time
    assert choose("chat", quotas, ctx=Context(now=NOW), direct=True).provider == "chatgpt"


def test_seconds_count_when_both_readings_have_them():
    """N10: a used-up row must not lose to one stamped earlier in the same minute."""
    rows = _rows((NOW + timedelta(seconds=50), "100"), (NOW + timedelta(seconds=10), "5"))
    now = NOW + timedelta(minutes=1)
    ctx = Context(now=now)
    only = RouterConfig(routes={"chat": ["chatgpt"]})
    quotas = latest_quota(rows, now, 1)
    assert choose("chat", quotas, only, ctx=ctx).provider is None
    assert choose("chat", quotas, only, ctx=ctx, direct=True).provider is None
    # A row without seconds in between does not make the last one look newest.
    between = _rows((NOW.isoformat(timespec="minutes"), "7"))
    quotas = latest_quota([rows[0], *between, rows[1]], now, 1)
    assert choose("chat", quotas, only, ctx=ctx).provider is None


def test_the_latest_reset_of_the_used_up_rows_is_the_one_reported():
    """N11: the owner must not be told to wait until a time that is still blocked."""
    rows = _rows((READ, "99"), (READ, "98"), ("garbage", "5"), window="5h")
    resets = [NOW + timedelta(minutes=m) for m in (15, 60, 15)]
    for row, reset in zip(rows, resets, strict=True):
        row["reset_at"] = reset.isoformat()
    # Written the other way round, so neither used-up row is settled.
    rows[0]["date"] = (READ + timedelta(minutes=5)).isoformat()
    assert latest_quota(rows, NOW, 1)[("chatgpt", "5h")].reset_at == resets[1]


@pytest.mark.parametrize("window", ["weekly", "5h"])
def test_the_hard_limit_ends_at_the_reset(window):
    quotas = _used_up_then(window, "garbage", reset=NOW + timedelta(minutes=5))
    later = _used_up_then(
        window, "garbage", reset=NOW + timedelta(minutes=5), now=NOW + timedelta(minutes=6)
    )
    direct = functools.partial(choose, "chat", ctx=Context(now=NOW), direct=True)
    assert direct(quotas).provider == "claude"
    assert direct(later).provider == "chatgpt"


def test_a_reset_ends_the_doubt_about_a_five_hour_window():
    """N7: otherwise one unreadable date could block the account for good."""
    quotas = _used_up_then("5h", "garbage", reset=NOW - timedelta(minutes=1))
    assert choose("engineering", quotas, ctx=Context(now=NOW)).provider == "chatgpt"


def test_a_clock_a_minute_off_is_fine():
    rows = _rows((NOW + timedelta(minutes=1), "5"))
    assert latest_quota(rows, NOW, 1)[("chatgpt", "weekly")].used_pct == 5


def test_two_refreshes_at_once_publish_one_after_the_other(tmp_path, monkeypatch):
    """N2: the slower one must not put an older hint back."""
    ledger, config = _ledger(tmp_path, _row("chatgpt", 10)), _write(tmp_path, TOML)
    out = tmp_path / "h.json"
    reading, go, real = threading.Event(), threading.Event(), usage._rows

    def slow_rows(path):
        rows = real(path)
        if threading.current_thread().name == "slow" and path == ledger:
            reading.set()
            go.wait(5)
        return rows

    monkeypatch.setattr(usage, "_rows", slow_rows)
    run = functools.partial(hints.refresh, ledger, config, out, NOW)
    slow = threading.Thread(target=run, name="slow")
    slow.start()
    assert reading.wait(5)
    with ledger.open("a", encoding="utf-8") as fh:
        fh.write(_row("chatgpt", 95) + "\n")  # typed in by hand meanwhile
    fast = threading.Thread(target=run, name="fast")
    fast.start()
    fast.join(0.3)
    go.set()
    slow.join(5)
    fast.join(5)
    assert json.loads(out.read_text())["agents"] == {}


def test_refresh_writes_one_entry_per_agent(tmp_path):
    out = tmp_path / "state" / "route-hints.json"
    note = hints.refresh(
        _ledger(tmp_path, _row("chatgpt", 60), _row("claude", 10)), _write(tmp_path, TOML), out, NOW
    )
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert data["generated_at"] == "2026-12-22T04:00:00Z"
    assert data["agents"]["main"] == {
        "account": "claude",
        "provider": "anthropic",
        "model": "claude-x",
        "valid_until": "2026-12-22T04:50:00Z",
    }
    assert set(data["agents"]) == {"main", "private"}
    assert "Claude" in note
    assert not list(out.parent.glob("*.tmp"))


def test_the_time_is_taken_after_the_wait_for_the_lock(tmp_path):
    """N8."""
    out, held = tmp_path / "h.json", []

    def clock():
        with pytest.raises(TimeoutError), locked(out, wait_s=0):
            pass
        held.append(True)
        return NOW

    hints.refresh(_ledger(tmp_path, _row("chatgpt", 10)), _write(tmp_path, TOML), out, clock)
    assert held


def test_turning_it_off_clears_the_file(tmp_path):
    ledger, out = _ledger(tmp_path, _row("chatgpt", 10)), tmp_path / "h.json"
    hints.refresh(ledger, _write(tmp_path, TOML), out, NOW)
    assert json.loads(out.read_text())["agents"]
    hints.refresh(ledger, _write(tmp_path, TOML.replace("= true", "= false")), out, NOW)
    assert json.loads(out.read_text())["agents"] == {}


@pytest.mark.parametrize(
    "text",
    [
        "not toml [",
        '[per_turn]\nenabled = "yes"',
        "routes = 1",  # GPT review of #113, item 9
        "dispatch = 1",
        "lanes = 1",
        "accounts = 1",
    ],
)
def test_broken_settings_clear_the_file_and_say_so(tmp_path, text):
    ledger, out = _ledger(tmp_path, _row("chatgpt", 10)), tmp_path / "h.json"
    hints.refresh(ledger, _write(tmp_path, TOML), out, NOW)
    note = hints.refresh(ledger, _write(tmp_path, text), out, NOW)
    assert "設定" in note
    assert json.loads(out.read_text())["agents"] == {}


def test_missing_ledger_writes_no_hint(tmp_path):
    out = tmp_path / "h.json"
    hints.refresh(tmp_path / "none.csv", _write(tmp_path, TOML), out, NOW)
    assert json.loads(out.read_text())["agents"] == {}


def test_command_line(tmp_path, capsys):
    out = tmp_path / "h.json"
    args = ["--ledger", str(tmp_path / "none.csv"), "--config", str(_write(tmp_path, TOML))]
    assert hints.main([*args, "--out", str(out)]) == 0
    assert "原本的模型" in capsys.readouterr().out
    assert out.exists()


# --- the secretary keeps it fresh -----------------------------------------------------


def _secretary(tmp_path, **kw):
    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"), quota_ledger=str(tmp_path / "quota-daily.csv"), **kw
    )
    system = SimpleNamespace(
        run=lambda *a, **k: SimpleNamespace(rc=1, out="", err="", timed_out=False), now=lambda: NOW
    )
    return system, cfg


def test_every_usage_refresh_rewrites_the_hints(tmp_path):
    """A failed read is recorded as unverified, so the old hint must go at once."""
    out = tmp_path / "h.json"
    ledger, config = _ledger(tmp_path, _row("chatgpt", 10)), _write(tmp_path, TOML)
    hints.refresh(ledger, config, out, NOW)
    system, cfg = _secretary(tmp_path, router_config=str(config), route_hints=str(out))
    assert "聊天自動選模型" in cli.refresh_usage(system, cfg)
    assert json.loads(out.read_text())["agents"] == {}


def test_a_reading_typed_in_by_hand_rewrites_the_hints(tmp_path):
    """GPT review of #113, item 6."""
    out, config = tmp_path / "h.json", _write(tmp_path, TOML)
    ledger = _ledger(tmp_path, _row("chatgpt", 10))
    hints.refresh(ledger, config, out, NOW)
    system, cfg = _secretary(tmp_path, router_config=str(config), route_hints=str(out))
    args = SimpleNamespace(
        action="quota", provider="chatgpt", window="weekly", pct=95.0, reset="", source="", note=""
    )
    code, text = cli._usage(args, system, cfg)
    assert code == 0
    assert "聊天自動選模型" in text
    assert json.loads(out.read_text())["agents"] == {}


def test_secretary_writes_nothing_unless_configured(tmp_path):
    system, cfg = _secretary(tmp_path)
    assert "聊天自動選模型" not in cli.refresh_usage(system, cfg)


def test_a_failing_hint_write_does_not_break_the_usage_refresh(tmp_path):
    config = _write(tmp_path, TOML)
    system, cfg = _secretary(tmp_path, router_config=str(config), route_hints=str(tmp_path))
    assert "寫不進去" in cli.refresh_usage(system, cfg)
