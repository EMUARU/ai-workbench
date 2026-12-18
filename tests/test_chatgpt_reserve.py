"""ChatGPT and Codex share one allowance (ADR 0014): the owner keeps a reserve by default."""

from pathlib import Path

import pytest

from ai_workbench.router.dispatch import (
    DEFAULT_PROVIDERS,
    Quota,
    RouterConfig,
    choose,
    load_config,
    normalize,
)

TEMPLATE = Path(__file__).parent.parent / "config/templates/router.example.toml"
# Only ChatGPT is a candidate, so a block cannot fall through to another provider.
ONLY_CHATGPT = RouterConfig(routes={"chat": ["chatgpt"]})


def q(pct):
    return {("chatgpt", "weekly"): Quota(pct)}


def test_default_has_a_20_pct_owner_reserve_without_pacing():
    rule = RouterConfig().rule("chatgpt")
    assert (rule.reserve_pct, rule.stop_at_weekly_pct, rule.pace, rule.tier) == (
        20,
        70,
        False,
        "standard",
    )
    assert DEFAULT_PROVIDERS["chatgpt"].reserve_pct == 20


def test_platform_stops_at_stop_minus_reserve():
    assert choose("chat", q(49), ONLY_CHATGPT).provider == "chatgpt"
    blocked = choose("chat", q(50), ONLY_CHATGPT)
    assert blocked.provider is None
    assert "留給你自己用" in blocked.skipped["chatgpt"]


def test_owner_direct_request_passes_the_reserve_but_not_a_full_quota():
    assert choose("chat", q(60), ONLY_CHATGPT, direct=True).provider == "chatgpt"
    assert choose("chat", q(100), ONLY_CHATGPT, direct=True).provider is None


@pytest.mark.parametrize("name", ["codex", "Codex", "gpt", "openai", "chatgpt"])
def test_codex_and_chatgpt_are_one_account(name):
    assert normalize(name) == "chatgpt"


def test_template_sets_the_same_reserve():
    rule = load_config(TEMPLATE).rule("chatgpt")
    assert (rule.reserve_pct, rule.stop_at_weekly_pct, rule.auto_dispatch) == (20, 70, True)


def test_owner_can_change_or_drop_the_reserve(tmp_path):
    cfg = tmp_path / "router.toml"
    cfg.write_text("[accounts.chatgpt]\nreserve_pct = 0\n", encoding="utf-8")
    assert load_config(cfg).rule("chatgpt").reserve_pct == 0
    cfg.write_text("[accounts.chatgpt]\nreserve_pct = 35\n", encoding="utf-8")
    assert load_config(cfg).rule("chatgpt").reserve_pct == 35


@pytest.mark.parametrize("section", ["", "[accounts.chatgpt]\nauto_dispatch = true\n"])
def test_low_stop_threshold_still_loads_and_leaves_platform_a_share(tmp_path, section):
    # An inherited default reserve is capped at half the stop, so it never makes the
    # config invalid or blocks the platform outright.
    cfg = tmp_path / "router.toml"
    cfg.write_text("[dispatch]\nstop_at_weekly_pct = 15\n" + section, encoding="utf-8")
    rule = load_config(cfg).rule("chatgpt")
    assert rule.stop_at_weekly_pct == 15 and rule.reserve_pct == 7.5


def test_explicit_reserve_at_or_above_stop_is_still_an_error(tmp_path):
    cfg = tmp_path / "router.toml"
    cfg.write_text(
        "[accounts.chatgpt]\nstop_at_weekly_pct = 20\nreserve_pct = 20\n", encoding="utf-8"
    )
    with pytest.raises(ValueError):
        load_config(cfg)
