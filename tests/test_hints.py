"""Per-turn route hints (#88): what ``router.hints`` may write for the chat plugin.

Expected values come from docs/router-per-turn.md, properties 1-6.
"""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.router import hints
from ai_workbench.router.dispatch import (
    FIVE_HOUR_FULL_PCT,
    Context,
    ProviderRule,
    Quota,
    RouterConfig,
    latest_quota,
    load_config,
)
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)
READ = NOW - timedelta(minutes=10)
RESET = NOW + timedelta(days=3)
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
    assert pick(weekly(chatgpt=80, claude=69)).account == "chatgpt"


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
    return quotas, cfg, hints.PerTurn(True, models, {"main": "chat"})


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
            and week.used_pct < 100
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
        '[per_turn.agents]\nmain = "review"',  # a review needs an author
        "[per_turn]\nenable = true",  # typo
    ],
)
def test_bad_settings_are_errors(tmp_path, bad):
    path = _write(tmp_path, bad)
    with pytest.raises(ValueError):
        hints.load_per_turn(path, load_config(path))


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
    assert [p.name for p in out.parent.iterdir()] == ["route-hints.json"]  # no temp file left


def test_turning_it_off_clears_the_file(tmp_path):
    ledger, out = _ledger(tmp_path, _row("chatgpt", 10)), tmp_path / "h.json"
    hints.refresh(ledger, _write(tmp_path, TOML), out, NOW)
    assert json.loads(out.read_text())["agents"]
    hints.refresh(ledger, _write(tmp_path, TOML.replace("= true", "= false")), out, NOW)
    assert json.loads(out.read_text())["agents"] == {}


@pytest.mark.parametrize("text", ["not toml [", '[per_turn]\nenabled = "yes"'])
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


def test_secretary_writes_nothing_unless_configured(tmp_path):
    system, cfg = _secretary(tmp_path)
    assert "聊天自動選模型" not in cli.refresh_usage(system, cfg)


def test_a_failing_hint_write_does_not_break_the_usage_refresh(tmp_path):
    config = _write(tmp_path, TOML)
    system, cfg = _secretary(tmp_path, router_config=str(config), route_hints=str(tmp_path))
    assert "寫不進去" in cli.refresh_usage(system, cfg)
