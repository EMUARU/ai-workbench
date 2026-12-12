import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_workbench.router import attribution as at
from ai_workbench.router.usage import _rows, record_quota, record_spend, report

T0 = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)


def h(n: float) -> datetime:
    return T0 + timedelta(hours=n)


def _ledger(tmp_path: Path, readings: list[tuple[float, str, str, float]]) -> Path:
    q = tmp_path / "ledger" / "quota-daily.csv"
    q.parent.mkdir(parents=True, exist_ok=True)
    for hour, provider, window, used in readings:
        record_quota(q, h(hour), provider, window, used)
    return q


def test_idle_intervals_are_certainly_owner_busy_ones_platform_bounded(tmp_path):
    q = _ledger(
        tmp_path,
        [
            (0, "claude", "weekly", 10),
            (1, "claude", "weekly", 14),
            (2, "claude", "weekly", 20),
            (3, "claude", "weekly", 21),
        ],
    )
    acts = [at.Activity("claude", h(1.2), h(1.8), "team-mode")]
    sp = at.subscription_split(_rows(q), acts, "claude", "weekly")
    # 0→1h idle: +4 owner; 1→2h busy: +6 platform; 2→3h idle: +1 owner; first 10% unknown
    assert (sp.total, sp.owner, sp.platform, sp.unknown) == (21, 5, 6, 10)
    assert "至少 5%" in sp.line() and "最多 6%" in sp.line() and "估計" in sp.line()


def test_window_restarts_after_reset(tmp_path):
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 90), (1, "claude", "weekly", 3), (2, "claude", "weekly", 8)],
    )
    sp = at.subscription_split(_rows(q), [], "claude", "weekly")
    # after the drop: the 3% since the reset and the +5 are both the owner's (platform idle)
    assert (sp.total, sp.owner, sp.platform, sp.unknown) == (8, 8, 0, 0)


def test_other_providers_activity_does_not_count(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    sp = at.subscription_split(
        _rows(q), [at.Activity("chatgpt", h(0.5), h(0.6))], "claude", "weekly"
    )
    assert sp.owner == 4 and sp.platform == 0


def test_unknown_provider_activity_counts_as_platform_for_everyone(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    sp = at.subscription_split(
        _rows(q), [at.Activity("unknown", h(0.5), h(0.6))], "claude", "weekly"
    )
    assert sp.owner == 0 and sp.platform == 4


def test_unreadable_activity_lines_remove_certainty(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    act = q.with_name(at.ACTIVITY_FILE)
    act.write_text('{"provider": "claude", "start": "nope"}\n', encoding="utf-8")
    acts, bad = at.load_activity(act)
    sp = at.subscription_split(_rows(q), acts, "claude", "weekly", bad)
    assert bad == 1 and sp.owner == 0 and sp.unknown == 5 and sp.notes


def test_chatgpt_app_window_gives_exact_split(tmp_path):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 40), (0, "chatgpt", "app", 25)])
    sp = at.subscription_split(_rows(q), [], "chatgpt", "weekly")
    assert sp.exact and (sp.owner, sp.platform) == (15, 25)
    assert "官方" in sp.line()


def test_chatgpt_app_reading_from_previous_week_is_ignored(tmp_path):
    q = _ledger(
        tmp_path,
        [(0, "chatgpt", "app", 25), (0, "chatgpt", "weekly", 60), (5, "chatgpt", "weekly", 2)],
    )
    sp = at.subscription_split(_rows(q), [], "chatgpt", "weekly")
    assert not sp.exact


def test_app_larger_than_total_is_not_trusted(tmp_path):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 10), (0, "chatgpt", "app", 30)])
    assert not at.subscription_split(_rows(q), [], "chatgpt", "weekly").exact


def test_eval_and_malformed_rows_skipped(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1)])
    with q.open("a", encoding="utf-8") as fh:
        fh.write(f"{h(1).isoformat()},claude,weekly,eval,50,,x,,\n")
        fh.write(f"{h(2).isoformat()},claude,weekly,daily,nan,,x,,\n")
        fh.write(f"{h(3).isoformat()},claude,weekly,daily,abc,,x,,\n")
    sp = at.subscription_split(_rows(q), [], "claude", "weekly")
    assert sp.total == 1


def test_log_and_load_roundtrip(tmp_path):
    p = tmp_path / "a.jsonl"
    at.log_activity(p, "Anthropic", h(0), h(1), "x")
    acts, bad = at.load_activity(p)
    assert bad == 0 and acts == [at.Activity("claude", h(0), h(1), "x")]
    with pytest.raises(ValueError):
        at.log_activity(p, "claude", h(1), h(0))


def test_run_wrapper_logs_even_when_command_fails(tmp_path):
    q = tmp_path / "quota-daily.csv"
    rc = at.main(
        [
            "--ledger",
            str(q),
            "run",
            "claude",
            "--task",
            "t",
            "--",
            "python",
            "-c",
            "raise SystemExit(3)",
        ]
    )
    acts, _ = at.load_activity(q.with_name(at.ACTIVITY_FILE))
    assert rc == 3 and len(acts) == 1 and acts[0].provider == "claude"


SESSIONS_1 = {
    "sessions": [
        {"key": "agent:main:web:1", "totalTokens": 100, "modelProvider": "openai-codex"},
        {"key": "agent:main:web:2", "totalTokens": 50, "model": "anthropic/claude-opus-5-5"},
        {"key": "agent:private:3", "totalTokens": 10, "model": "mystery-model"},
    ]
}


def test_sessions_poll_baseline_then_growth():
    acts, snap = at.sessions_activity(SESSIONS_1, {}, h(0), h(0))
    assert acts == []  # first poll only sets the baseline
    grown = {
        "sessions": [
            dict(s, totalTokens=s["totalTokens"] + (5 if i != 0 else 0))
            for i, s in enumerate(SESSIONS_1["sessions"])
        ]
        + [{"key": "new", "totalTokens": 7, "provider": "anthropic"}]
    }
    acts, _ = at.sessions_activity(grown, snap, h(0), h(1))
    assert sorted(a.provider for a in acts) == ["claude", "claude", "unknown"]
    assert all((a.start, a.end) == (h(0), h(1)) for a in acts)


def test_sessions_poll_ignores_bad_rows():
    bad = {"sessions": [{"key": "a", "totalTokens": None}, {"totalTokens": 5}]}
    acts, snap = at.sessions_activity(bad, {"a": 1}, h(0), h(1))
    assert acts == [] and snap == {}


ANTHROPIC_REPORT = {
    "data": [
        {
            "starting_at": "2026-12-01T00:00:00Z",
            "ending_at": "2026-12-02T00:00:00Z",
            "results": [
                {"amount": "123.45", "currency": "USD", "workspace_id": "wrkspc_platform"},
                {"amount": "200", "currency": "USD", "workspace_id": None},
            ],
        },
        {
            "starting_at": "2026-11-30T00:00:00Z",
            "ending_at": "2026-12-01T00:00:00Z",
            "results": [{"amount": "50", "currency": "USD", "workspace_id": "wrkspc_platform"}],
        },
    ],
    "has_more": False,
}

OPENAI_REPORT = {
    "object": "page",
    "data": [
        {
            "object": "bucket",
            "start_time": 1796083200,
            "end_time": 1796169600,
            "results": [
                {
                    "object": "organization.costs.result",
                    "amount": {"value": 0.42, "currency": "usd"},
                    "project_id": "proj_plat",
                },
                {
                    "object": "organization.costs.result",
                    "amount": {"value": 1.5, "currency": "usd"},
                    "project_id": "proj_me",
                },
            ],
        }
    ],
}


def test_anthropic_cost_report_cents_by_workspace():
    t = at.import_costs(ANTHROPIC_REPORT, "anthropic", {"wrkspc_platform"})
    assert t == {
        ("2026-12", "platform"): pytest.approx(1.2345),
        ("2026-12", "personal"): pytest.approx(2.0),
        ("2026-11", "platform"): pytest.approx(0.5),
    }


def test_openai_cost_report_dollars_by_project():
    t = at.import_costs(OPENAI_REPORT, "openai", {"proj_plat"})
    month = datetime.fromtimestamp(1796083200, UTC).strftime("%Y-%m")
    assert t == {(month, "platform"): pytest.approx(0.42), (month, "personal"): pytest.approx(1.5)}


@pytest.mark.parametrize(
    ("vendor", "report"),
    [
        (
            "anthropic",
            {
                "data": [
                    {
                        "starting_at": "2026-12-01",
                        "results": [{"amount": "1", "currency": "EUR", "workspace_id": "w"}],
                    }
                ]
            },
        ),
        (
            "openai",
            {
                "data": [
                    {"start_time": 0, "results": [{"amount": {"value": "nan", "currency": "usd"}}]}
                ]
            },
        ),
        ("anthropic", {"data": [{"results": []}]}),
        ("gemini", {"data": [{"starting_at": "2026-12-01", "results": []}]}),
    ],
)
def test_unrecognised_reports_raise(vendor, report):
    with pytest.raises((ValueError, KeyError)):
        at.import_costs(report, vendor, set())


def test_reimport_replaces_only_auto_rows(tmp_path):
    spend = tmp_path / "spend.csv"
    record_spend(spend, "2026-12", "anthropic API", "api", "9", note="manual entry")
    record_spend(spend, "2026-12", "ChatGPT Plus", "subscription", "20")
    at.write_costs(
        spend, at.import_costs(ANTHROPIC_REPORT, "anthropic", {"wrkspc_platform"}), "anthropic"
    )
    at.write_costs(
        spend, at.import_costs(ANTHROPIC_REPORT, "anthropic", {"wrkspc_platform"}), "anthropic"
    )
    rows = _rows(spend)
    auto = [r for r in rows if r["note"].startswith("auto:")]
    assert len(auto) == 3 and len(rows) == 5
    assert {(r["month"], r["scope"], r["amount_usd"]) for r in auto} == {
        ("2026-12", "platform", "1.23"),
        ("2026-12", "personal", "2.00"),
        ("2026-11", "platform", "0.50"),
    }


def test_report_shows_split_only_once_logging_exists(tmp_path):
    from zoneinfo import ZoneInfo

    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    spend = q.with_name("spend.csv")
    tz = ZoneInfo("Asia/Taipei")
    assert "還沒開始記錄" in report(q, spend, h(2), tz)
    at.log_activity(q.with_name(at.ACTIVITY_FILE), "chatgpt", h(0), h(0.1))
    text = report(q, spend, h(2), tz)
    assert "你自己至少 4%" in text


def test_cli_split_and_import(tmp_path, capsys):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 40), (0, "chatgpt", "app", 25)])
    assert at.main(["--ledger", str(q), "split"]) == 0
    assert "平台 25%" in capsys.readouterr().out
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps(ANTHROPIC_REPORT), encoding="utf-8")
    assert (
        at.main(
            [
                "--ledger",
                str(q),
                "import-costs",
                str(rep),
                "--vendor",
                "anthropic",
                "--platform-id",
                "wrkspc_platform",
            ]
        )
        == 0
    )
    assert "平台：US$1.23" in capsys.readouterr().out


def test_secretary_poll_logs_sessions_that_grew(tmp_path):
    from ai_workbench.doctor.system import CmdResult
    from ai_workbench.secretary.cli import poll_platform_activity
    from ai_workbench.secretary.config import SecretaryConfig

    class Sys:
        def __init__(self, t, out):
            self.t, self.out = t, out

        def now(self):
            return self.t

        def run(self, cmd, timeout_s):
            assert cmd[1:] == ["sessions", "--all-agents", "--json"]
            return CmdResult(0, "[info] gateway ok\n" + json.dumps(self.out))

    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"), quota_ledger=str(tmp_path / "ledger/quota-daily.csv")
    )
    first = {"sessions": [{"key": "k", "totalTokens": 10, "modelProvider": "anthropic"}]}
    grown = {"sessions": [{"key": "k", "totalTokens": 30, "modelProvider": "anthropic"}]}
    assert poll_platform_activity(Sys(h(0), first), cfg) == 0
    assert poll_platform_activity(Sys(h(0.25), grown), cfg) == 1
    acts, bad = at.load_activity(tmp_path / "ledger" / at.ACTIVITY_FILE)
    assert bad == 0 and acts == [at.Activity("claude", h(0), h(0.25), "openclaw:k")]
    # a failed command logs nothing and keeps the old snapshot

    class Down(Sys):
        def run(self, cmd, timeout_s):
            return CmdResult(1, "", err="gateway down")

    assert poll_platform_activity(Down(h(0.5), {}), cfg) == 0
