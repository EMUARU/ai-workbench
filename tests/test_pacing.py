from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.router import outcomes
from ai_workbench.router.dispatch import (
    Context,
    ProviderRule,
    Quota,
    RouterConfig,
    build_context,
    choose,
    load_config,
)
from ai_workbench.router.usage import record_quota, record_spend

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def cfg(**rules):
    base = {
        "chatgpt": ProviderRule(),
        "claude": ProviderRule(tier="strong", pace=True, notify_each_dispatch=True),
    }
    return RouterConfig(providers=base | rules)


def weekly(provider, used, reset_in_days):
    return {(provider, "weekly"): Quota(used, reset_at=NOW + timedelta(days=reset_in_days))}


# --- pacing ------------------------------------------------------------------


def test_ahead_of_pace_strong_account_only_takes_hard_work():
    # 2 days into the week (5 days to reset): budget 70% -> allowed now 70*(2/7+0.15)=30.5%
    quotas = weekly("claude", 40, 5) | weekly("chatgpt", 10, 5)
    d = choose("writing", quotas, cfg(), ctx=Context(now=NOW))
    assert d.provider == "chatgpt"
    assert "照進度現在應在 30% 以內" in d.skipped["claude"]
    d = choose("hard", quotas, cfg(), ctx=Context(now=NOW))
    assert d.provider == "claude" and "超前進度" in d.reason


def test_on_pace_strong_account_takes_normal_work():
    quotas = weekly("claude", 20, 5)
    assert choose("writing", quotas, cfg(), ctx=Context(now=NOW)).provider == "claude"


def test_late_in_week_the_whole_budget_opens():
    quotas = weekly("claude", 65, 0.2)
    assert choose("writing", quotas, cfg(), ctx=Context(now=NOW)).provider == "claude"


def test_unknown_reset_paces_conservatively():
    quotas = {("claude", "weekly"): Quota(40)}
    d = choose("writing", quotas, cfg(), ctx=Context(now=NOW))
    assert d.provider is None and "無法照進度控管" in d.skipped["claude"]
    d = choose("hard", quotas, cfg(), ctx=Context(now=NOW))
    assert d.provider == "claude" and "只因是困難工作" in d.reason


def test_owner_reserve_stops_before_the_threshold():
    c = cfg(claude=ProviderRule(tier="strong", reserve_pct=20))  # platform budget 50%
    d = choose("hard", weekly("claude", 52, 1) | weekly("chatgpt", 0, 1), c, ctx=Context(now=NOW))
    assert d.provider == "chatgpt" and "留給你自己用" in d.skipped["claude"]


# --- API accounts --------------------------------------------------------------


def test_api_account_runs_until_monthly_cap():
    c = cfg(**{"claude-api": ProviderRule(kind="api", tier="strong", monthly_cap_usd=10)})
    c = RouterConfig(routes={"hard": ["claude-api", "chatgpt"]}, providers=c.providers)
    ctx = Context(now=NOW, api_spent={"claude-api": 3.5})
    assert choose("hard", {}, c, ctx=ctx).provider == "claude-api"
    ctx = Context(now=NOW, api_spent={"claude-api": 10})
    d = choose("hard", weekly("chatgpt", 1, 3), c, ctx=ctx)
    assert d.provider == "chatgpt" and "達上限 US$10" in d.skipped["claude-api"]


def test_api_account_without_cap_or_spend_data_is_not_used():
    c = RouterConfig(
        routes={"hard": ["a", "b"]},
        providers={"a": ProviderRule(kind="api"), "b": ProviderRule(kind="api", monthly_cap_usd=5)},
    )
    d = choose("hard", {}, c, ctx=Context(now=NOW))
    assert d.provider is None
    assert "沒有設月上限" in d.skipped["a"] and "不知道本月花費" in d.skipped["b"]


# --- rework promotion ---------------------------------------------------------


def test_class_with_high_rework_goes_straight_to_strong():
    quotas = weekly("claude", 10, 5) | weekly("chatgpt", 10, 5)
    c = RouterConfig(routes={"engineering": ["chatgpt", "claude"]}, providers=cfg().providers)
    plain = choose("engineering", quotas, c, ctx=Context(now=NOW))
    assert plain.provider == "chatgpt"
    ctx = Context(now=NOW, rework={"engineering": (2, 5)})  # 40% >= 30%
    d = choose("engineering", quotas, c, ctx=ctx)
    assert d.provider == "claude" and "返工率 40%" in d.reason
    few = Context(now=NOW, rework={"engineering": (2, 3)})  # too few samples
    assert choose("engineering", quotas, c, ctx=few).provider == "chatgpt"


def test_promoted_class_still_respects_pacing():
    quotas = weekly("claude", 60, 5) | weekly("chatgpt", 10, 5)
    c = RouterConfig(routes={"engineering": ["chatgpt", "claude"]}, providers=cfg().providers)
    d = choose("engineering", quotas, c, ctx=Context(now=NOW, rework={"engineering": (5, 5)}))
    assert d.provider == "chatgpt" and "照進度" in d.skipped["claude"]


def test_rework_rates_count_only_non_strong_recent_rows(tmp_path):
    path = tmp_path / outcomes.OUTCOMES_FILE
    c = cfg()
    outcomes.record(path, NOW - timedelta(days=1), "engineering", "chatgpt", "rework")
    outcomes.record(path, NOW - timedelta(days=1), "engineering", "GPT", "ok")  # alias
    outcomes.record(path, NOW - timedelta(days=1), "engineering", "claude", "rework")  # strong
    outcomes.record(path, NOW - timedelta(days=40), "engineering", "chatgpt", "rework")  # old
    outcomes.record(path, NOW - timedelta(days=1), "writing", "chatgpt", "escalated")
    rates = outcomes.rework_rates(outcomes.load(path), c, NOW, 30)
    assert rates == {"engineering": (1, 2), "writing": (1, 1)}
    with pytest.raises(ValueError):
        outcomes.record(path, NOW, "engineering", "chatgpt", "meh")


# --- config and context from files ---------------------------------------------


def test_accounts_are_config_driven(tmp_path):
    p = tmp_path / "router.toml"
    p.write_text(
        """
[dispatch]
stop_at_weekly_pct = 70

[routes]
hard = ["claude", "claude-api", "gemini-pro"]

[accounts.claude]
auto_dispatch = true
tier = "strong"
pace = true
reserve_pct = 15

[accounts.claude-api]
kind = "api"
tier = "strong"
auto_dispatch = true
monthly_cap_usd = 20

[accounts.gemini-pro]
tier = "standard"
auto_dispatch = true

[rework]
threshold = 0.5
min_samples = 3
""",
        encoding="utf-8",
    )
    c = load_config(p)
    assert c.rule("claude") == ProviderRule(
        auto_dispatch=True, notify_each_dispatch=True, tier="strong", reserve_pct=15, pace=True
    )
    assert c.rule("claude-api").kind == "api" and c.rule("claude-api").monthly_cap_usd == 20
    assert c.rule("gemini-pro").auto_dispatch and c.rule("gemini-pro").tier == "standard"
    assert (c.rework_threshold, c.rework_min_samples) == (0.5, 3)


@pytest.mark.parametrize(
    "body",
    [
        'kind = "credits"',
        'tier = "ultra"',
        "reserve_pct = 80",
        "monthly_cap_usd = -1",
        "reserve_pct = nan",
    ],
)
def test_bad_account_settings_rejected(tmp_path, body):
    p = tmp_path / "router.toml"
    p.write_text(f"[accounts.x]\n{body}\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


@pytest.mark.parametrize(
    "body",
    [
        '[accounts.x]\nauto_dispatch = "true"\n',
        '[accounts.x]\npace = "yes"\n',
        '[dispatch]\nprivate_local_only = "true"\n',  # must not silently become false
        "[dispatch]\nstop_at_weekly_pct = nan\n",
        "[dispatch]\nstop_at_weekly_pct = 0\n",
        "[dispatch]\nstale_hours = -1\n",
        "[rework]\nmin_samples = 0\n",
        "[rework]\nthreshold = nan\n",
        "[rework]\nthreshold = -0.1\n",
        "[rework]\ndays = 0\n",
    ],
)
def test_doubtful_settings_are_errors_not_guesses(tmp_path, body):
    p = tmp_path / "router.toml"
    p.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(p)


# --- hard limits behind soft ones (review finding) -----------------------------


def five(provider, used, reset_in_hours=2):
    return {(provider, "5h"): Quota(used, reset_at=NOW + timedelta(hours=reset_in_hours))}


@pytest.mark.parametrize("override", [False, True])
def test_direct_cannot_pass_a_hard_limit_hidden_behind_a_soft_one(override):
    off = RouterConfig(
        routes={"hard": ["claude"]},
        providers={"claude": ProviderRule(tier="strong", auto_dispatch=False)},
    )
    for quotas, why in (
        (weekly("claude", 80, 3) | five("claude", 99), "5 小時"),  # soft: over threshold
        (weekly("claude", 100, 3), "已用完"),  # soft: auto-dispatch off
    ):
        d = choose("hard", quotas, off, ctx=Context(now=NOW), direct=True, override=override)
        assert d.provider is None and why in d.skipped["claude"]
        assert not any("破例用 Claude" in o for o in d.options)


def test_direct_cannot_use_api_account_without_cap_or_spend():
    c = cfg(api=ProviderRule(kind="api", tier="strong", auto_dispatch=False))
    c = RouterConfig(routes={"hard": ["api"]}, providers=c.providers)
    d = choose("hard", {}, c, ctx=Context(now=NOW), override=True)
    assert d.provider is None and not d.override and "月上限" in d.skipped["api"]
    c2 = RouterConfig(
        routes={"hard": ["api"]},
        providers={"api": ProviderRule(kind="api", monthly_cap_usd=5, auto_dispatch=False)},
    )
    d = choose("hard", {}, c2, ctx=Context(now=NOW), override=True)
    assert d.provider is None and "不知道本月花費" in d.skipped["api"]
    assert any("明講金額" in o for o in d.options)


def test_options_wait_for_the_window_that_blocked():
    quotas = weekly("claude", 30, 4) | five("claude", 97, 2)
    c = RouterConfig(routes={"hard": ["claude"]}, providers=cfg().providers)
    d = choose("hard", quotas, c, ctx=Context(now=NOW))
    assert d.options == ["排到 12/12 22:00 額度重置後再做：不花額度，要等"]


def test_recommended_option_has_most_quota_left():
    c = RouterConfig(
        routes={"writing": ["claude", "chatgpt"]},
        providers={
            "claude": ProviderRule(tier="strong", stop_at_weekly_pct=70),
            "chatgpt": ProviderRule(stop_at_weekly_pct=70),
        },
    )
    quotas = weekly("claude", 95, 3) | weekly("chatgpt", 75, 3)
    d = choose("writing", quotas, c, ctx=Context(now=NOW))
    assert "ChatGPT（建議）" in d.options[0]


def test_api_account_with_no_rows_this_month_is_unknown_and_bad_amounts_block(tmp_path):
    c = RouterConfig(
        providers={"claude-api": ProviderRule(kind="api", monthly_cap_usd=5)},
    )
    ledger = tmp_path / "quota-daily.csv"
    record_quota(ledger, NOW, "chatgpt", "weekly", 10)
    spend = tmp_path / "spend.csv"
    record_spend(spend, "2026-11", "claude-api", "api", "1")
    assert "claude-api" not in build_context(ledger, NOW, c).api_spent
    record_spend(spend, "2026-12", "claude-api", "api", "-3")
    assert build_context(ledger, NOW, c).api_spent["claude-api"] == float("inf")


def test_reroute_tries_configured_subscriptions_and_paces(tmp_path):
    from ai_workbench.router.dispatch import reroute_after_refusal

    c = RouterConfig(
        providers={
            "chatgpt": ProviderRule(),
            "gemini": ProviderRule(kind="subscription"),
            "claude": ProviderRule(tier="strong", pace=True),
        }
    )
    quotas = weekly("gemini", 10, 3) | weekly("claude", 60, 5)
    d = reroute_after_refusal("chat", "legal q", ["chatgpt"], quotas, {}, c, ctx=Context(now=NOW))
    assert d.provider == "gemini"
    quotas = weekly("gemini", 90, 3) | weekly("claude", 60, 5)
    d = reroute_after_refusal("chat", "legal q", ["chatgpt"], quotas, {}, c, ctx=Context(now=NOW))
    assert d.provider is None and "照進度" in d.skipped["claude"]


def test_build_context_reads_platform_api_spend_and_outcomes(tmp_path):
    ledger = tmp_path / "quota-daily.csv"
    record_quota(ledger, NOW, "chatgpt", "weekly", 10)
    spend = tmp_path / "spend.csv"
    record_spend(spend, "2026-12", "claude-api", "api", "4")
    record_spend(spend, "2026-12", "claude-api", "api", "9", scope="personal")  # owner's own
    record_spend(spend, "2026-11", "claude-api", "api", "50")  # last month
    outcomes.record(ledger.with_name(outcomes.OUTCOMES_FILE), NOW, "chat", "chatgpt", "rework")
    c = RouterConfig(providers=cfg().providers | {"claude-api": ProviderRule(kind="api")})
    ctx = build_context(ledger, NOW, c)
    assert ctx.api_spent == {"claude-api": 4.0}
    assert ctx.rework == {"chat": (1, 1)}


# --- the owner is never left without help (PO, 2026-12-13) ----------------------


def test_owner_direct_request_is_not_held_by_platform_limits():
    quotas = weekly("claude", 66, 5) | weekly("chatgpt", 90, 5)
    c = RouterConfig(
        routes={"writing": ["claude", "chatgpt"]},
        providers={
            "claude": ProviderRule(tier="strong", pace=True, reserve_pct=10),
            "chatgpt": ProviderRule(),
        },
    )
    background = choose("writing", quotas, c, ctx=Context(now=NOW))
    assert background.provider is None and background.options
    mine = choose("writing", quotas, c, ctx=Context(now=NOW), direct=True)
    assert mine.provider == "claude" and "你直接要的" in mine.reason and not mine.override


def test_override_is_marked_and_notified_but_hard_limits_hold():
    quotas = weekly("claude", 75, 5)
    c = RouterConfig(routes={"hard": ["claude"]}, providers={"claude": ProviderRule(tier="strong")})
    d = choose("hard", quotas, c, ctx=Context(now=NOW), override=True)
    assert d.provider == "claude" and d.override and d.notify
    assert d.line().startswith("破例派給")
    full = choose("hard", weekly("claude", 100, 5), c, ctx=Context(now=NOW), override=True)
    assert full.provider is None and "用完" in full.skipped["claude"]
    api = RouterConfig(
        routes={"hard": ["x"]}, providers={"x": ProviderRule(kind="api", monthly_cap_usd=5)}
    )
    d = choose("hard", {}, api, ctx=Context(now=NOW, api_spent={"x": 5}), override=True)
    assert d.provider is None  # money limits need explicit consent, not an override


def test_blocked_decision_lists_short_options_with_essentials():
    quotas = weekly("claude", 60, 4) | weekly("chatgpt", 72, 3)
    c = RouterConfig(
        routes={"writing": ["claude", "chatgpt"]},
        providers={"claude": ProviderRule(tier="strong", pace=True), "chatgpt": ProviderRule()},
    )
    d = choose("writing", quotas, c, ctx=Context(now=NOW))
    assert d.provider is None
    first, second, queue = d.options
    assert first.startswith("說「現在就做」破例用 Claude（建議）")
    assert "品質最好" in first and "週額度剩 40%" in first and "不另外花錢" in first
    assert "12/16 20:00 重置" in first  # Taipei time
    assert second.startswith("說「現在就做」破例用 ChatGPT") and "（建議）" not in second
    assert queue.startswith("排到 12/15 20:00 額度重置後再做")  # the earliest reset
    assert "你可以：" in d.line() and d.line().endswith("等你決定")


def test_cli_override_is_logged(tmp_path, capsys):
    import json

    from ai_workbench.router.__main__ import OVERRIDES_FILE
    from ai_workbench.router.__main__ import main as router_main

    ledger = tmp_path / "quota-daily.csv"
    record_quota(ledger, datetime.now(UTC), "chatgpt", "weekly", 80)
    assert router_main(["chat", "--ledger", str(ledger), "--json"]) == 2
    out = json.loads(capsys.readouterr().out)
    assert out["provider"] is None and out["options"]
    assert router_main(["chat", "--ledger", str(ledger), "--override", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["provider"] == "chatgpt" and out["override"] is True
    assert "chatgpt" in (tmp_path / OVERRIDES_FILE).read_text(encoding="utf-8")
