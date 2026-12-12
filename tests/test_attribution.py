import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from ai_workbench.router import attribution as at
from ai_workbench.router.usage import _rows, record_quota, record_spend, report

T0 = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=1)


def h(n: float) -> datetime:
    return T0 + timedelta(hours=n)


def _ledger(tmp_path: Path, readings, reset_at: str = "") -> Path:
    q = tmp_path / "ledger" / "quota-daily.csv"
    q.parent.mkdir(parents=True, exist_ok=True)
    for hour, provider, window, used, *rest in readings:
        record_quota(q, h(hour), provider, window, used, reset_at=rest[0] if rest else reset_at)
    return q


def _log(cov=((-100, 100),), acts=()) -> at.Log:
    return at.Log(
        activity=[at.Activity(p, h(a), h(b)) for p, a, b in acts],
        coverage=[(h(a), h(b)) for a, b in cov],
    )


def split(q, log, provider="claude", now=NOW):
    return at.subscription_split(_rows(q), log, provider, "weekly", now)


# --- bounds ------------------------------------------------------------------


def test_idle_watched_is_owner_busy_is_platform_first_part_unknown(tmp_path):
    q = _ledger(
        tmp_path,
        [
            (0, "claude", "weekly", 10),
            (1, "claude", "weekly", 14),
            (2, "claude", "weekly", 20),
            (3, "claude", "weekly", 21),
        ],
    )
    sp = split(q, _log(acts=[("claude", 1.4, 1.5)]))
    # 0→1 idle: +4 owner; 1→2 busy: +6 platform; 2→3 idle: +1 owner; first 10% unknown
    assert (sp.total, sp.owner, sp.platform, sp.unknown) == (21, 5, 6, 10)
    assert "至少 5%" in sp.line() and "最多 6%" in sp.line() and "估計" in sp.line()


def test_unwatched_time_is_unknown_not_owner(tmp_path):
    # review H4: watching only started late Tue; Mon→Wed must not count as the owner's
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 0), (48, "claude", "weekly", 45), (72, "claude", "weekly", 50)],
    )
    sp = split(q, _log(cov=[(40, 80)]), now=h(80))
    assert (sp.owner, sp.platform, sp.unknown) == (5, 0, 45)


def test_activity_padding_catches_late_reporting(tmp_path):
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 1), (1, "claude", "weekly", 1), (1.2, "claude", "weekly", 9)],
    )
    # the job ended at 0:59; the provider counted it only by 1:12
    sp = split(q, _log(acts=[("claude", 0.5, 0.98)]))
    assert sp.owner == 0 and sp.platform == 8


def test_small_drop_between_sources_is_not_a_reset(tmp_path):
    # review H1: manual 31 then OpenClaw 30 a minute later, platform busy before
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 0), (10, "claude", "weekly", 31), (10.5, "claude", "weekly", 30)],
    )
    sp = split(q, _log(acts=[("claude", 0, 9.99)]))
    assert sp.owner == 0 and sp.platform == 31 and sp.total == 31


def test_same_time_readings_are_one_observation(tmp_path):
    # review H2: manual 35 and OpenClaw 30 at 10:00 must not make 5% "certainly owner"
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 0), (10, "claude", "weekly", 35), (10, "claude", "weekly", 30)],
    )
    sp = split(q, _log(acts=[("claude", 1, 2)]))
    assert sp.owner == 0 and sp.platform == 35


def test_reset_time_starts_a_new_window_even_without_a_drop(tmp_path):
    # review H3: 40% last week, reset at 10:00, 50% now; platform busy after the reset
    reset = h(10).isoformat()
    nxt = h(10 + 168).isoformat()
    q = _ledger(tmp_path, [(0, "claude", "weekly", 40, reset), (12, "claude", "weekly", 50, nxt)])
    sp = split(q, _log(acts=[("claude", 11, 11.5)]))
    assert sp.total == 50 and sp.owner == 0 and sp.platform == 50


def test_reading_past_its_reset_is_unknown(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 40, h(5).isoformat())])
    sp = split(q, _log(), now=h(6))
    assert sp.total is None and "已重置" in sp.line()


def test_big_drop_without_reset_time_starts_new_window(tmp_path):
    q = _ledger(
        tmp_path,
        [(0, "claude", "weekly", 90), (1, "claude", "weekly", 3), (2, "claude", "weekly", 8)],
    )
    sp = split(q, _log())
    # the 3% since the (unknown) reset moment is unknown; +5 watched and idle is the owner's
    assert (sp.total, sp.owner, sp.platform, sp.unknown) == (8, 5, 0, 3)


def test_other_providers_activity_does_not_count(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    assert split(q, _log(acts=[("chatgpt", 0.5, 0.6)])).owner == 4


def test_unknown_provider_activity_counts_as_platform_for_everyone(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    sp = split(q, _log(acts=[("unknown", 0.5, 0.6)]))
    assert sp.owner == 0 and sp.platform == 4


@pytest.mark.parametrize("name", ["claude-code", "github-copilot", "anthropic-vertex", ""])
def test_unrecognised_provider_names_become_unknown(name):
    # review H6
    assert at.provider_name(name) == "unknown"


def test_unreadable_log_lines_remove_certainty(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    act = q.with_name(at.ACTIVITY_FILE)
    at.log_coverage(act, h(-1), h(2))
    with act.open("a", encoding="utf-8") as fh:
        fh.write('{"provider": "claude", "start": "nope"}\n')
    log = at.load_log(act)
    sp = split(q, log)
    assert log.bad_lines == 1 and sp.owner == 0 and sp.unknown == 5 and sp.notes


# --- ChatGPT app window ------------------------------------------------------


def test_chatgpt_app_window_paired_gives_exact_split(tmp_path):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 40), (0.1, "chatgpt", "app", 25)])
    sp = split(q, _log(), "chatgpt")
    assert sp.exact and (sp.owner, sp.platform) == (15, 25) and "官方" in sp.line()


def test_stale_app_reading_is_not_exact(tmp_path):
    # review M3: Monday's app reading can't split Friday's total
    q = _ledger(
        tmp_path,
        [(0, "chatgpt", "app", 10), (0, "chatgpt", "weekly", 12), (96, "chatgpt", "weekly", 60)],
    )
    sp = split(q, _log(cov=[(-1, 100)]), "chatgpt", now=h(97))
    assert not sp.exact and any("不是同時記" in n for n in sp.notes)


def test_app_larger_than_total_is_not_trusted(tmp_path):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 10), (0, "chatgpt", "app", 30)])
    assert not split(q, _log(), "chatgpt").exact


def test_eval_and_malformed_rows_skipped(tmp_path):
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1)])
    with q.open("a", encoding="utf-8") as fh:
        fh.write(f"{h(1).isoformat()},claude,weekly,eval,50,,x,,\n")
        fh.write(f"{h(2).isoformat()},claude,weekly,daily,nan,,x,,\n")
        fh.write(f"{h(3).isoformat()},claude,weekly,daily,abc,,x,,\n")
    assert split(q, _log()).total == 1


# --- activity log and polling ------------------------------------------------


def test_log_roundtrip_rounds_end_up(tmp_path):
    p = tmp_path / "x" / "a.jsonl"  # folder is created
    at.log_activity(p, "Anthropic", h(0), h(1) + timedelta(microseconds=10), "x")
    log = at.load_log(p)
    assert log.activity == [at.Activity("claude", h(0), h(1) + timedelta(seconds=1), "x")]
    with pytest.raises(ValueError):
        at.log_activity(p, "claude", h(1), h(0))


def test_run_wrapper_keeps_exit_code_and_logs_from_any_folder(tmp_path, monkeypatch):
    q = tmp_path / "data" / "ledger" / "quota-daily.csv"
    monkeypatch.setenv(at.LEDGER_ENV, str(q))
    monkeypatch.chdir(tmp_path)  # a worktree with no ledger folder
    rc = at.main(["run", "claude", "--task", "t", "--", "python", "-c", "raise SystemExit(3)"])
    log = at.load_log(q.with_name(at.ACTIVITY_FILE))
    assert rc == 3 and [a.provider for a in log.activity] == ["claude"]


def test_run_rejects_unknown_provider(tmp_path):
    with pytest.raises(SystemExit):
        at.main(["--ledger", str(tmp_path / "q.csv"), "run", "claude-code", "--", "true"])


def test_log_requires_timezone(tmp_path):
    with pytest.raises(SystemExit):
        at.main(
            [
                "--ledger",
                str(tmp_path / "q.csv"),
                "log",
                "claude",
                "--start",
                "2026-12-12T10:00",
                "--end",
                "2026-12-12T11:00",
            ]
        )
    assert (
        at.main(
            [
                "--ledger",
                str(tmp_path / "q.csv"),
                "log",
                "claude",
                "--start",
                "2026-12-12T10:00+08:00",
                "--end",
                "2026-12-12T11:00+08:00",
            ]
        )
        == 0
    )
    assert at.load_log(tmp_path / at.ACTIVITY_FILE).activity[0].start == datetime(
        2026, 12, 12, 2, 0, tzinfo=UTC
    )


def S(*rows):
    return {
        "sessions": [
            dict(zip(("key", "totalTokens", "modelProvider"), r, strict=False)) for r in rows
        ]
    }


def test_sessions_first_poll_is_baseline_only():
    acts, snap = at.sessions_activity(S(("a", 100, "openai")), None, h(0), h(0))
    assert acts == [] and snap == {"a": [100, "chatgpt"]}


def test_sessions_any_change_new_or_gone_is_activity():
    prev = {
        "grew": [10, "claude"],
        "shrank": [100, "claude"],
        "same": [5, "chatgpt"],
        "gone": [7, "claude"],
        "legacy": 3,
    }
    now = S(
        ("grew", 20, "anthropic"),
        ("shrank", 50, "anthropic"),
        ("same", 5, "openai"),
        ("new", 1, "mystery"),
        ("legacy", 4, "openai"),
    )
    acts, _ = at.sessions_activity(now, prev, h(0), h(1))
    got = sorted((a.task, a.provider) for a in acts)
    assert got == [
        ("openclaw:gone (gone)", "claude"),
        ("openclaw:grew", "claude"),
        ("openclaw:legacy", "chatgpt"),
        ("openclaw:new", "unknown"),
        ("openclaw:shrank", "claude"),
    ]


def test_sessions_empty_previous_is_not_a_first_poll():
    # review L1: the last poll saw no sessions; new ones now are activity
    acts, _ = at.sessions_activity(S(("a", 5, "anthropic")), {}, h(0), h(1))
    assert len(acts) == 1


def test_sessions_bad_rows_ignored():
    acts, snap = at.sessions_activity(
        {
            "sessions": [
                {"key": "a", "totalTokens": None},
                {"totalTokens": 5},
                {"key": "b", "totalTokens": True},
                "x",
            ]
        },
        {},
        h(0),
        h(1),
    )
    assert acts == [] and snap == {}


def test_poll_writes_coverage_after_baseline(tmp_path):
    state, act = tmp_path / "s.json", tmp_path / "a.jsonl"
    assert at.poll(S(("a", 1, "anthropic")), state, act, h(0)) == 0
    assert at.load_log(act).coverage == []
    assert at.poll(S(("a", 1, "anthropic")), state, act, h(0.5)) == 0
    assert at.poll(S(("a", 9, "anthropic")), state, act, h(1)) == 1
    log = at.load_log(act)
    assert log.coverage == [(h(0), h(0.5)), (h(0.5), h(1))]
    assert log.activity == [at.Activity("claude", h(0.5), h(1), "openclaw:a")]


def test_secretary_poll_end_to_end(tmp_path):
    from ai_workbench.doctor.system import CmdResult
    from ai_workbench.secretary.cli import poll_platform_activity
    from ai_workbench.secretary.config import SecretaryConfig

    class Sys:
        def __init__(self, t, out, rc=0):
            self.t, self.out, self.rc = t, out, rc

        def now(self):
            return self.t

        def run(self, cmd, timeout_s):
            assert cmd[1:] == ["sessions", "--all-agents", "--json"]
            return CmdResult(self.rc, "[info] gateway ok\n" + json.dumps(self.out))

    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"), quota_ledger=str(tmp_path / "ledger/quota-daily.csv")
    )
    assert poll_platform_activity(Sys(h(0), S(("k", 10, "anthropic"))), cfg) == 0
    assert poll_platform_activity(Sys(h(0.25), {}, rc=1), cfg) == 0  # gateway down: nothing
    assert poll_platform_activity(Sys(h(0.5), S(("k", 30, "anthropic"))), cfg) == 1
    log = at.load_log(tmp_path / "ledger" / at.ACTIVITY_FILE)
    # the failed poll left the gap to the next successful one, which covers it
    assert log.coverage == [(h(0), h(0.5))]
    assert log.activity == [at.Activity("claude", h(0), h(0.5), "openclaw:k")]


# --- paid API costs ----------------------------------------------------------


ANTHROPIC = {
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

OPENAI = {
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
                    "api_key_id": "key_me",
                },
            ],
        }
    ],
}


def test_anthropic_cents_by_workspace():
    d = at.daily_costs(ANTHROPIC, "anthropic", {"wrkspc_platform"})
    assert d["2026-12-01"] == pytest.approx({"platform": 1.2345, "personal": 2.0})
    assert d["2026-11-30"] == pytest.approx({"platform": 0.5, "personal": 0})


def test_openai_dollars_by_project():
    d = at.daily_costs(OPENAI, "openai", {"proj_plat"})
    day = datetime.fromtimestamp(1796083200, UTC).strftime("%Y-%m-%d")
    assert d == {day: pytest.approx({"platform": 0.42, "personal": 1.5})}


@pytest.mark.parametrize(
    ("vendor", "rep"),
    [
        (
            "anthropic",
            {
                "data": [
                    {
                        "starting_at": "2026-12-01T00:00:00Z",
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
        ("anthropic", {"data": [], "has_more": True}),
        ("gemini", {"data": []}),
    ],
)
def test_unrecognised_or_partial_reports_raise(vendor, rep):
    with pytest.raises((ValueError, KeyError)):
        at.daily_costs(rep, vendor, set())


def _bucket(day: str, cents: str) -> dict:
    return {
        "starting_at": f"{day}T00:00:00Z",
        "results": [{"amount": cents, "currency": "USD", "workspace_id": "w"}],
    }


def test_partial_imports_merge_by_day_and_keep_other_rows(tmp_path):
    # review M2: importing 1–10 Dec and then 11–20 Dec keeps both
    spend = tmp_path / "spend.csv"
    record_spend(spend, "2026-12", "anthropic API", "api", "9", note="manual entry")
    record_spend(spend, "2026-12", "ChatGPT Plus", "subscription", "20")
    at.import_costs(
        spend,
        "anthropic",
        at.daily_costs({"data": [_bucket("2026-12-01", "1000")]}, "anthropic", {"w"}),
    )
    at.import_costs(
        spend,
        "anthropic",
        at.daily_costs({"data": [_bucket("2026-12-11", "500")]}, "anthropic", {"w"}),
    )
    # re-importing a day replaces it rather than doubling
    at.import_costs(
        spend,
        "anthropic",
        at.daily_costs({"data": [_bucket("2026-12-11", "500")]}, "anthropic", {"w"}),
    )
    rows = _rows(spend)
    auto = [r for r in rows if r["note"].startswith("auto:")]
    assert [(r["month"], r["scope"], r["amount_usd"]) for r in auto] == [
        ("2026-12", "platform", "15.00")
    ]
    assert len(rows) == 3


def test_unknown_columns_survive_rewrite(tmp_path):
    spend = tmp_path / "spend.csv"
    spend.write_text(
        "month,item,kind,amount_usd,scope,extra\n2026-12,x,other,1,,keep\n", encoding="utf-8"
    )
    at.import_costs(spend, "openai", {"2026-12-02": {"platform": 1.0, "personal": 0.0}})
    assert _rows(spend)[0]["extra"] == "keep"


# --- report and CLI ----------------------------------------------------------


def test_report_shows_split_only_once_watching(tmp_path):
    tz = ZoneInfo("Asia/Taipei")
    q = _ledger(tmp_path, [(0, "claude", "weekly", 1), (1, "claude", "weekly", 5)])
    spend = q.with_name("spend.csv")
    assert "還沒開始記錄" in report(q, spend, h(2), tz)
    at.log_coverage(q.with_name(at.ACTIVITY_FILE), h(-1), h(2))
    assert "你自己至少 4%" in report(q, spend, h(2), tz)


def test_cli_split_and_import(tmp_path, capsys):
    q = _ledger(tmp_path, [(0, "chatgpt", "weekly", 40), (0, "chatgpt", "app", 25)])
    assert at.main(["--ledger", str(q), "split"]) == 0
    assert "平台 25%" in capsys.readouterr().out
    rep = tmp_path / "r.json"
    rep.write_text(json.dumps(ANTHROPIC), encoding="utf-8")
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


def test_dash_dash_only_for_run(tmp_path):
    with pytest.raises(SystemExit):
        at.main(["--ledger", str(tmp_path / "q.csv"), "split", "--", "x"])
