from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.router import usage
from ai_workbench.router.__main__ import main
from ai_workbench.router.dispatch import (
    ProviderRule,
    Quota,
    RouterConfig,
    choose,
    latest_quota,
    load_config,
    route,
)

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
OPEN = RouterConfig(
    providers={
        "chatgpt": ProviderRule(),
        "claude": ProviderRule(notify_each_dispatch=True),
        "muse": ProviderRule(),
    }
)


def q(**weekly):
    return {(p, "weekly"): Quota(v) for p, v in weekly.items()}


def test_hard_task_goes_to_claude_with_a_notice():
    d = choose("hard", q(claude=48, chatgpt=10), OPEN)
    assert d.provider == "claude" and d.notify
    assert d.line() == "派給 Claude Pro：本週已用 48%，停派門檻 70%"


def test_claude_stops_at_threshold_and_work_falls_back():
    d = choose("hard", q(claude=70, chatgpt=10), OPEN)
    assert d.provider == "chatgpt"
    assert "達停派門檻 70%" in d.skipped["claude"]


def test_unknown_reading_never_dispatches():
    quotas = {("claude", "weekly"): Quota(None, "讀數已超過 24 小時")}
    d = choose("hard", quotas, OPEN)
    assert d.provider is None
    assert "讀數已超過 24 小時" in d.skipped["claude"]
    assert d.skipped["chatgpt"] == "帳本沒有每週讀數"
    assert d.line().startswith("沒有自動派工")


def test_auto_dispatch_off_is_respected():
    cfg = RouterConfig(providers={"claude": ProviderRule(auto_dispatch=False)})
    d = choose("hard", q(claude=0, chatgpt=0), cfg)
    assert d.provider == "chatgpt" and d.skipped["claude"] == "設定為不自動派工"


def test_full_five_hour_window_skips_provider():
    quotas = q(chatgpt=10, muse=5) | {("chatgpt", "5h"): Quota(97)}
    assert choose("engineering", quotas, OPEN).provider == "muse"


def test_private_data_only_goes_local():
    cfg = RouterConfig(routes={"private": ["claude", "local"]}, providers=OPEN.providers)
    d = choose("private", q(claude=0), cfg)
    assert d.provider == "local" and d.skipped == {"claude": "私密資料不出筆電"}


def test_reviewer_differs_from_author():
    d = choose("review", q(claude=10, chatgpt=10), OPEN, author="claude")
    assert d.provider == "chatgpt"


def test_unknown_task_type_is_an_error():
    with pytest.raises(ValueError):
        choose("gossip", {}, OPEN)


def _ledger(tmp_path, rows):
    path = tmp_path / "quota-daily.csv"
    for when, prov, win, pct, reset in rows:
        usage.record_quota(path, when, prov, win, pct, reset)
    return path


def test_ledger_readings_go_stale_or_reset():
    rows = [
        {
            "date": (NOW - timedelta(hours=30)).isoformat(),
            "provider": "claude",
            "window": "weekly",
            "used_pct": "40",
            "reset_at": "",
        },
        {
            "date": (NOW - timedelta(hours=1)).isoformat(),
            "provider": "chatgpt",
            "window": "weekly",
            "used_pct": "20",
            "reset_at": (NOW - timedelta(minutes=5)).isoformat(),
        },
        {
            "date": NOW.isoformat(),
            "provider": "muse",
            "window": "weekly",
            "used_pct": "unverified",
            "reset_at": "",
        },
    ]
    quotas = latest_quota(rows, NOW, 24)
    assert quotas[("claude", "weekly")].why_unknown == "讀數已超過 24 小時"
    assert "已重置" in quotas[("chatgpt", "weekly")].why_unknown
    assert quotas[("muse", "weekly")].why_unknown == "讀數未驗證"


def test_route_reads_the_ledger_and_config(tmp_path):
    ledger = _ledger(
        tmp_path,
        [
            (NOW - timedelta(hours=2), "claude", "weekly", 30, ""),
            (NOW - timedelta(hours=1), "chatgpt", "weekly", 5, ""),
        ],
    )
    cfg_path = tmp_path / "router.toml"
    cfg_path.write_text(
        "[dispatch]\nstop_at_weekly_pct = 25\n[providers.claude]\nnotify_each_dispatch = true\n"
        "[providers.openclaw]\nchatgpt_app_limit_pct = 60\n",
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    d = route("writing", ledger, NOW, cfg)
    assert d.provider == "chatgpt" and "達停派門檻 25%" in d.skipped["claude"]


def test_template_config_loads():
    from pathlib import Path

    cfg = load_config(Path(__file__).parent.parent / "config/templates/router.example.toml")
    assert cfg.rule("claude").auto_dispatch is False
    assert cfg.routes["private"] == ["local"]


def test_cli_exit_code_and_json(tmp_path, capsys):
    ledger = tmp_path / "none.csv"
    assert main(["private", "--ledger", str(ledger), "--json"]) == 0
    assert '"provider": "local"' in capsys.readouterr().out
    assert main(["hard", "--ledger", str(ledger)]) == 2
