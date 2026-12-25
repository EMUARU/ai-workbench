"""Claude's own usage report fills in when OpenClaw gives no Claude reading (#79)."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai_workbench import vendors
from ai_workbench.doctor.system import CmdResult
from ai_workbench.router.dispatch import ProviderRule, RouterConfig, choose, latest_quota
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig

TIMED_OUT = -2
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

    def run(openclaw_out, claude_out, rc=0, claude=None):
        ran = []

        def call(cmd, timeout):
            ran.append(cmd)
            out = {"openclaw": openclaw_out, "claude": claude_out}.get(cmd[0], "{}")
            if cmd[0] == "claude" and rc == TIMED_OUT:
                return CmdResult(TIMED_OUT, err="timed out")  # as RealSystem: the output is lost
            bad = out is None or (cmd[0] == "claude" and rc)
            return CmdResult(int(bool(bad)), out or "")

        settings = {"claude": claude} if claude else {}
        cfg = SecretaryConfig(state_dir=str(tmp_path), openclaw="openclaw", vendors=settings)
        note = cli.refresh_usage(SimpleNamespace(now=lambda: NOW, run=call), cfg)
        rows = [r for r in cli.usage._rows(path) if r["provider"] == "claude"]
        got = {(r["window"], r["used_pct"], r["source"]) for r in rows}
        return got, [c for c in ran if c[0] == "claude" and "/usage" in c], note

    run.ledger = path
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


def test_a_timeout_may_have_been_a_model_turn_79(refresh):
    """A real report takes seconds; an answer from the model may not end in time."""
    _, ran, note = refresh(openclaw("openai"), lines(), rc=TIMED_OUT)
    assert len(ran) == 1 and "逾時" in note
    got, ran, _ = refresh(openclaw("openai"), lines())
    assert not ran and {p for _, p, _ in got} == {"unverified"}


def test_the_day_off_also_holds_without_openclaw_79(refresh):
    only_cli = {"openclaw": ""}
    answer = '{"type": "result", "num_turns": 1}'
    _, ran, _ = refresh(openclaw("openai"), answer, claude=only_cli)
    assert len(ran) == 1
    got, ran, note = refresh(openclaw("openai"), lines(), claude=only_cli)
    assert not ran and {p for _, p, _ in got} == {"unverified"}
    assert "先停一天" in note


@pytest.mark.parametrize(
    ("session", "used"),
    [
        ({"percent": 101}, 100),
        ({"percent": 100, "resets_at": None}, 100),
        ({"percent": 95, "resets_at": None}, 95),  # the router stops at 95%
    ],
    ids=["over", "no-reset", "nearly-full-no-reset"],
)
def test_a_full_window_blocks_dispatch_even_when_the_report_is_odd_79(refresh, session, used):
    got, _, _ = refresh(openclaw("openai"), lines([{**LIMITS[0], **session}, LIMITS[1]]))
    assert ("5h", f"{used}", "claude /usage") in got
    quotas = latest_quota(cli.usage._rows(refresh.ledger), NOW, 1)
    cfg = RouterConfig(
        routes={"hard": ["claude"]}, providers={"claude": ProviderRule(auto_dispatch=True)}
    )
    decision = choose("hard", quotas, cfg)
    assert decision.provider is None and f"5 小時額度已用 {used}%" in decision.skipped["claude"]


def test_a_window_that_is_not_full_still_needs_its_reset_79(refresh):
    got, _, _ = refresh(
        openclaw("openai"), lines([{**LIMITS[0], "percent": 94, "resets_at": None}])
    )
    assert {(w, p) for w, p, _ in got} == {("5h", "unverified"), ("weekly", "unverified")}


def test_a_command_with_its_own_windows_is_read_as_before_79(refresh):
    """Settings written before ``line`` existed name a command that prints one JSON object."""
    own = {
        "openclaw": "",
        "usage_cmd": ["claude", "/usage", "--json"],
        "windows": {"weekly": {"used": "week.used", "reset": "week.reset"}},
    }
    out = json.dumps({"week": {"used": 12, "reset": "2026-12-24T07:00:00Z"}}, indent=1)
    got, _, _ = refresh(openclaw("openai"), out, claude=own)
    assert got == {("weekly", "12", "claude /usage")}


@pytest.mark.parametrize("indent", [None, 1])
@pytest.mark.parametrize("as_list", [False, True])
def test_an_owners_own_command_also_stops_after_a_model_turn_79(refresh, indent, as_list):
    own = {
        "usage_cmd": ["claude", "-p", "/usage", "--output-format", "json"],
        "windows": {"weekly": {"used": "week.used", "reset": "week.reset"}},
    }
    answer = {"type": "result", "num_turns": 1}
    out = json.dumps([{"type": "system"}, answer] if as_list else answer, indent=indent)
    _, ran, note = refresh(openclaw("openai"), out, claude=own)
    assert len(ran) == 1 and vendors.MODEL_TURN in note
    _, ran, _ = refresh(openclaw("openai"), out, claude=own)
    assert not ran


def test_a_check_that_is_also_the_usage_command_still_runs_79(tmp_path, monkeypatch):
    """Muse checks its sign-in with its usage command, also when OpenClaw has its numbers."""
    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    monkeypatch.setattr(cli, "_ledgers", lambda cfg: (tmp_path / "q.csv", tmp_path / "s.csv"))
    seen = {}
    monkeypatch.setattr(cli.sign_ins, "record", lambda path, watched: seen.update(watched))

    def call(cmd, timeout):
        if cmd[0] == "muse":
            return CmdResult(1, "credential_rejected")
        return CmdResult(0, openclaw("openai", "anthropic") if cmd[0] == "openclaw" else "{}")

    cfg = SecretaryConfig(
        state_dir=str(tmp_path),
        openclaw="openclaw",
        vendors={"muse": {"openclaw": "meta"}},
    )
    cli.refresh_usage(SimpleNamespace(now=lambda: NOW, run=call), cfg, scheduled=True)
    assert seen["muse"] == vendors.FAILED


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
