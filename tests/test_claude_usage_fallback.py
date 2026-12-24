"""Claude's own usage report fills in when OpenClaw gives no Claude reading (#79)."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai_workbench import vendors
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 22, 16, 6, tzinfo=UTC)
# The shape seen on the laptop (Claude Code 2.1.353, 2026-12-22), without ids.
LIMITS = [
    {"kind": "session", "percent": 100, "resets_at": "2026-12-22T19:40:00Z", "is_active": True},
    {"kind": "weekly_all", "percent": 33, "resets_at": "2026-12-24T07:00:00Z", "is_active": False},
]


def lines(limits=LIMITS):
    report = {"rate_limits": None if limits is None else {"limits": limits}}
    out = [
        {"type": "system", "subtype": "init"},
        {"type": "assistant", "message": {"content": []}, "usage_report": report},
        {"type": "result", "num_turns": 0, "total_cost_usd": 0},
    ]
    return "\n".join(json.dumps(x) for x in out)


def openclaw(*providers):
    usage = {
        "openai": {"label": "Week", "usedPercent": 30, "resetAt": 1798300000000},
        "anthropic": {"label": "Week", "usedPercent": 44, "resetAt": 1798300000000},
    }
    found = [{"provider": p, "windows": [usage[p]]} for p in providers]
    return json.dumps({"usage": {"providers": found}})


@pytest.fixture
def refresh(tmp_path, monkeypatch):
    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    path = tmp_path / "q.csv"
    monkeypatch.setattr(cli, "_ledgers", lambda cfg: (path, tmp_path / "s.csv"))

    def run(openclaw_out, claude_out, rc=0):
        ran = []

        def call(cmd, timeout):
            ran.append(cmd)
            out = {"openclaw": openclaw_out, "claude": claude_out}.get(cmd[0], "{}")
            bad = out is None or (cmd[0] == "claude" and rc)
            return SimpleNamespace(rc=int(bool(bad)), out=out or "", err="", timed_out=False)

        cfg = SecretaryConfig(state_dir=str(tmp_path), openclaw="openclaw")
        note = cli.refresh_usage(SimpleNamespace(now=lambda: NOW, run=call), cfg)
        rows = [r for r in cli.usage._rows(path) if r["provider"] == "claude"]
        got = {(r["window"], r["used_pct"], r["source"]) for r in rows}
        return got, [c for c in ran if c[0] == "claude" and "/usage" in c], note

    return run


def test_not_run_while_openclaw_reads_claude_79(refresh):
    got, ran, _ = refresh(openclaw("openai", "anthropic"), lines())
    assert got == {("weekly", "44", "openclaw")} and not ran


@pytest.mark.parametrize("openclaw_out", [openclaw("openai"), None])
def test_fills_in_when_openclaw_has_no_claude_79(refresh, openclaw_out):
    got, ran, _ = refresh(openclaw_out, lines())
    assert got == {("5h", "100", "claude /usage"), ("weekly", "33", "claude /usage")}
    assert len(ran) == 1


@pytest.mark.parametrize(
    "out",
    [lines(None), lines([]), "", "not json", '{"type": "result", "result": "a normal answer"}'],
)
def test_no_report_is_unverified_never_zero_79(refresh, out):
    got, _, _ = refresh(openclaw("openai"), out)
    assert {(w, p) for w, p, _ in got} == {("5h", "unverified"), ("weekly", "unverified")}


def test_a_failed_command_is_unverified_79(refresh):
    got, _, note = refresh(openclaw("openai"), lines(), rc=1)
    assert {p for _, p, _ in got} == {"unverified"} and "claude /usage" in note


def test_a_missing_window_is_unverified_79(refresh):
    got, _, _ = refresh(openclaw("openai"), lines(LIMITS[:1]))
    assert {(w, p) for w, p, _ in got} == {("5h", "100"), ("weekly", "unverified")}


def test_a_model_scoped_row_is_not_the_weekly_limit_79(refresh):
    scoped = {**LIMITS[1], "kind": "weekly_scoped", "percent": 1}
    got, _, _ = refresh(openclaw("openai"), lines([scoped, *LIMITS]))
    assert ("weekly", "33", "claude /usage") in got


def test_a_model_turn_stops_the_command_for_a_day_79(refresh):
    """If "/usage" is ever answered by the model, it must not cost quota every half hour."""
    answer = '{"type": "result", "result": "hi", "num_turns": 1}'
    _, ran, note = refresh(openclaw("openai"), answer)
    assert len(ran) == 1 and vendors.MODEL_TURN in note
    got, ran, _ = refresh(openclaw("openai"), lines())
    assert not ran and {p for _, p, _ in got} == {"unverified"}


def test_a_model_turn_counts_even_when_the_command_fails_79(refresh):
    """Such as a turn that ends in an error: it was asked as a question all the same."""
    answer = '{"type": "result", "is_error": true, "num_turns": 1}'
    _, ran, note = refresh(openclaw("openai"), answer, rc=1)
    assert len(ran) == 1 and vendors.MODEL_TURN in note
    _, ran, _ = refresh(openclaw("openai"), lines())
    assert not ran


@pytest.mark.parametrize("providers", [("openai", "anthropic"), ("openai",)])
def test_the_sign_in_is_still_watched_when_asked_79(tmp_path, monkeypatch, providers):
    """A vendor with a fallback command keeps its sign-in check, whoever gave the numbers."""
    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    monkeypatch.setattr(cli, "_ledgers", lambda cfg: (tmp_path / "q.csv", tmp_path / "s.csv"))
    seen, ran = {}, []
    monkeypatch.setattr(cli.sign_ins, "record", lambda path, watched: seen.update(watched))

    def call(cmd, timeout):
        ran.append(cmd)
        out = {"openclaw": openclaw(*providers), "claude": lines()}.get(cmd[0], "{}")
        return SimpleNamespace(rc=0, out=out, err="", timed_out=False)

    cfg = SecretaryConfig(
        state_dir=str(tmp_path), openclaw="openclaw", vendors={"claude": {"watch": True}}
    )
    cli.refresh_usage(SimpleNamespace(now=lambda: NOW, run=call), cfg, scheduled=True)
    assert seen["claude"] == vendors.OK
    assert ran.count(["claude", "auth", "status"]) == 1
    assert sum("/usage" in c for c in ran) == ("anthropic" not in providers)
