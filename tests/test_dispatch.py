from datetime import UTC, datetime, timedelta
from pathlib import Path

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
# Every provider switched on, to test the quota rules on their own.
OPEN = RouterConfig(
    providers={
        "chatgpt": ProviderRule(),
        "claude": ProviderRule(notify_each_dispatch=True),
        "muse": ProviderRule(),
        "local": ProviderRule(),
    }
)


def q(**weekly):
    return {(p, "weekly"): Quota(v) for p, v in weekly.items()}


def test_hard_task_goes_to_claude_with_a_notice():
    d = choose("hard", q(claude=48, chatgpt=10), OPEN)
    assert d.provider == "claude" and d.notify
    assert d.line() == "派給 Claude Pro：本週已用 48%，停派門檻 70%；5 小時額度不明"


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
    assert d.line().startswith("現在沒有派工")


def test_defaults_without_config_keep_claude_and_muse_manual():
    d = choose("engineering", q(chatgpt=10, muse=0, claude=0) | {("chatgpt", "5h"): Quota(97)})
    assert d.provider is None
    assert d.skipped["chatgpt"] == "5 小時額度已用 97%"
    assert d.skipped["muse"] == d.skipped["claude"] == "設定為不自動派工"
    assert RouterConfig().rule("claude").notify_each_dispatch
    assert not RouterConfig().rule("someone-new").auto_dispatch


def test_unknown_five_hour_reading_is_named_not_blocking():
    quotas = q(chatgpt=10) | {("chatgpt", "5h"): Quota(None, "讀數已超過 5 小時")}
    assert choose("chat", quotas, OPEN).reason.endswith("5 小時額度不明")


def test_private_goes_to_cloud_by_default():
    # the owner chose cloud models for private conversations (2026-12-12)
    d = choose("private", q(chatgpt=10, claude=0), OPEN)
    assert d.provider == "chatgpt"


def test_private_local_only_when_configured():
    cfg = RouterConfig(
        routes={"private": ["claude", "local"], "review": ["claude", "chatgpt"]},
        providers=OPEN.providers,
        private_local_only=True,
    )
    d = choose("private", q(claude=0), cfg)
    assert d.provider == "local" and d.skipped == {"claude": "私密資料不出筆電"}
    d = choose("review", q(claude=0, chatgpt=0), cfg, author="claude", private=True)
    assert d.provider == "local"


def test_reviewer_differs_from_author_under_any_name():
    assert choose("review", q(claude=10, chatgpt=10), OPEN, author="claude").provider == "chatgpt"
    # CONTRIBUTING names authors "Codex" or "GPT": both are the ChatGPT provider.
    for author in ("Codex", "gpt", " ChatGPT "):
        assert choose("review", q(claude=10, chatgpt=10), OPEN, author=author).provider == "claude"
    with pytest.raises(ValueError):
        choose("review", q(claude=10), OPEN)


def test_unknown_task_type_is_an_error():
    with pytest.raises(ValueError):
        choose("gossip", {}, OPEN)


def row(hours_ago, provider, window, pct, reset=""):
    return {
        "date": (NOW - timedelta(hours=hours_ago)).isoformat(),
        "provider": provider,
        "window": window,
        "used_pct": pct,
        "reset_at": reset,
    }


def test_ledger_readings_unknown_when_stale_reset_unverified_or_malformed():
    just_reset = (NOW - timedelta(minutes=5)).isoformat()
    rows = [
        row(30, "claude", "weekly", "40"),
        row(1, "chatgpt", "weekly", "20", just_reset),
        row(0, "muse", "weekly", "unverified"),
        row(0, "Claude", "5H", "48%"),
        row(0, "chatgpt", "5h", "nan"),
    ]
    quotas = latest_quota(rows, NOW, 24)
    assert quotas[("claude", "weekly")].why_unknown == "讀數已超過 24 小時"
    assert "已重置" in quotas[("chatgpt", "weekly")].why_unknown
    assert quotas[("muse", "weekly")].why_unknown == "讀數未驗證"
    assert quotas[("claude", "5h")].why_unknown == "讀數格式錯誤（48%）"
    assert quotas[("chatgpt", "5h")].why_unknown == "讀數格式錯誤（nan）"


def _ledger(tmp_path):
    path = tmp_path / "quota-daily.csv"
    usage.record_quota(path, NOW - timedelta(minutes=50), "claude", "weekly", 30)
    usage.record_quota(path, NOW - timedelta(minutes=30), "chatgpt", "weekly", 5)
    return path


def test_route_reads_the_ledger_and_config(tmp_path):
    ledger = _ledger(tmp_path)
    cfg_path = tmp_path / "router.toml"
    # 草's real file has a non-provider [providers.openclaw] table; it must not break loading.
    cfg_path.write_text(
        "[dispatch]\nstop_at_weekly_pct = 25\n[providers.claude]\nnotify_each_dispatch = true\n"
        "[providers.openclaw]\nchatgpt_app_limit_pct = 60\n",
        encoding="utf-8",
    )
    d = route("writing", ledger, NOW, load_config(cfg_path))
    assert d.provider == "chatgpt" and d.skipped["claude"] == "設定為不自動派工"

    cfg_path.write_text(
        "[dispatch]\nstop_at_weekly_pct = 25\n[providers.Claude]\nauto_dispatch = true\n"
        '[routes]\nwriting = ["Anthropic", "chatgpt"]\n',
        encoding="utf-8",
    )
    cfg = load_config(cfg_path)
    assert cfg.rule("claude").notify_each_dispatch  # kept from the safe default
    d = route("writing", ledger, NOW, cfg)
    assert d.provider == "chatgpt" and "達停派門檻 25%" in d.skipped["claude"]


def test_default_limit_is_one_hour(tmp_path):
    """Owner rule 2026-12-13: a reading older than an hour never decides a dispatch."""
    path = tmp_path / "quota-daily.csv"
    usage.record_quota(path, NOW - timedelta(minutes=61), "chatgpt", "weekly", 5)
    d = route("chat", path, NOW)
    assert d.provider is None and "讀數已超過 1 小時" in d.skipped["chatgpt"]


def test_route_list_must_be_a_list(tmp_path):
    cfg_path = tmp_path / "router.toml"
    cfg_path.write_text('[routes]\nhard = "claude"\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(cfg_path)


def test_template_config_loads():
    cfg = load_config(Path(__file__).parent.parent / "config/templates/router.example.toml")
    assert cfg.rule("claude").auto_dispatch is False
    assert cfg.rule("muse").auto_dispatch is False
    assert cfg.routes["private"] == ["chatgpt", "claude"]
    claude = cfg.rule("claude")
    assert (claude.tier, claude.pace, claude.reserve_pct) == ("strong", True, 30)
    assert cfg.private_local_only is False


def test_cli_exit_codes_and_json(tmp_path, capsys):
    assert main(["hard", "--ledger", str(tmp_path / "none.csv")]) == 3
    assert "找不到帳本" in capsys.readouterr().err
    ledger = tmp_path / "quota-daily.csv"
    ledger.write_text("date,provider,window,purpose,used_pct\n", encoding="utf-8")
    assert main(["private", "--ledger", str(ledger), "--json"]) == 2  # no readings: wait
    assert '"provider": null' in capsys.readouterr().out
    assert main(["hard", "--ledger", str(ledger)]) == 2
    with pytest.raises(SystemExit):
        main(["review", "--ledger", str(ledger)])
