"""Bounds the router must keep, checked over generated inputs (property-based, #71).

Each property is one invariant from ``docs/router.md`` 「可證明的上限」. Hypothesis
generates the accounts, readings, spend and task; any counterexample it finds is a
bug in either the router or the stated bound.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.router.dispatch import (
    FIVE_HOUR_FULL_PCT,
    NO_QUOTA,
    PACE_SLACK,
    Context,
    ProviderRule,
    Quota,
    RouterConfig,
    choose,
    load_config,
    pace_status,
)

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
NAMES = ["chatgpt", "claude", "muse", "api1", "local"]
TASKS = ["chat", "research", "engineering", "review", "hard", "writing", "private"]
pct = st.floats(0, 100, allow_nan=False)


@st.composite
def rules(draw, name):
    if name == "local":
        return ProviderRule(tier="light", auto_dispatch=draw(st.booleans()))
    kind = "api" if name == "api1" else "subscription"
    stop = draw(st.floats(1, 100))
    reserve = draw(st.one_of(st.just(0.0), st.floats(0, stop, exclude_max=True)))
    return ProviderRule(
        auto_dispatch=draw(st.booleans()),
        stop_at_weekly_pct=stop,
        kind=kind,
        tier=draw(st.sampled_from(["strong", "standard", "light"])),
        reserve_pct=reserve if kind == "subscription" else 0.0,
        monthly_cap_usd=draw(st.sampled_from([0.0, 5.0, 10.0])) if kind == "api" else 0.0,
        pace=draw(st.booleans()),
    )


@st.composite
def quota(draw):
    used = draw(st.one_of(st.none(), pct))
    reset = draw(st.one_of(st.none(), st.floats(0.01, 7).map(lambda d: NOW + timedelta(days=d))))
    return Quota(used, "" if used is not None else "讀數未驗證", reset)


@st.composite
def worlds(draw):
    providers = {n: draw(rules(n)) for n in NAMES}
    routes = {t: draw(st.permutations(NAMES)) for t in TASKS}
    cfg = RouterConfig(
        routes=routes,
        providers=providers,
        private_local_only=draw(st.booleans()),
    )
    quotas = {}
    for n in NAMES:
        for window in ("weekly", "5h"):
            if draw(st.booleans()):
                quotas[(n, window)] = draw(quota())
    spent = {}
    if draw(st.booleans()):
        spent["api1"] = draw(st.sampled_from([0.0, 4.99, 5.0, 9.99, 10.0, float("inf")]))
    rework = {t: (draw(st.integers(0, 20)), 20) for t in TASKS if draw(st.booleans())}
    task = draw(st.sampled_from(TASKS))
    author = (
        draw(st.sampled_from(NAMES))
        if task == "review"
        else draw(st.none() | st.sampled_from(NAMES))
    )
    return dict(
        task_type=task,
        quotas=quotas,
        cfg=cfg,
        author=author,
        private=draw(st.booleans()),
        ctx=Context(now=NOW, api_spent=spent, rework=rework),
        direct=draw(st.booleans()),
        override=draw(st.booleans()),
    )


def _weekly(w, p):
    q = w["quotas"].get((p, "weekly"))
    return None if q is None else q.used_pct


@settings(max_examples=1000, deadline=None)
@given(worlds())
def test_hard_limits_hold_even_for_the_owner(w):
    """Invariant H: a full quota or a reached/unknown API cap is never dispatched to,
    whatever the owner says (direct/override only lift the platform's own limits)."""
    d = choose(**w)
    p = d.provider
    if p is None or p in NO_QUOTA:
        return
    rule = w["cfg"].rule(p)
    if rule.kind == "api":
        spent = w["ctx"].api_spent.get(p)
        assert rule.monthly_cap_usd > 0
        assert spent is not None and spent < rule.monthly_cap_usd
        return
    used = _weekly(w, p)
    assert used is None or used < 100
    five = w["quotas"].get((p, "5h"))
    assert five is None or five.used_pct is None or five.used_pct < FIVE_HOUR_FULL_PCT


@settings(max_examples=1000, deadline=None)
@given(worlds())
def test_platform_never_eats_the_owner_reserve(w):
    """Invariant R: without the owner's word, a subscription account is dispatched to
    only on a known reading below min(stop, stop - reserve); unknown never means go."""
    w = w | {"direct": False, "override": False}
    d = choose(**w)
    p = d.provider
    if p is None or p in NO_QUOTA or w["cfg"].rule(p).kind == "api":
        return
    rule = w["cfg"].rule(p)
    used = _weekly(w, p)
    assert rule.auto_dispatch
    assert used is not None, "unknown reading must never dispatch background work"
    assert used < rule.stop_at_weekly_pct - rule.reserve_pct


@settings(max_examples=1000, deadline=None)
@given(worlds())
def test_paced_account_takes_only_hard_work_when_ahead(w):
    """Invariant P: on a paced account, non-hard background work is dispatched only
    while usage is within the pace line budget * (elapsed share of week + slack)."""
    w = w | {"direct": False, "override": False}
    d = choose(**w)
    p = d.provider
    if p is None or p in NO_QUOTA:
        return
    rule = w["cfg"].rule(p)
    if not rule.pace or rule.kind == "api" or w["task_type"] == "hard":
        return
    q = w["quotas"][(p, "weekly")]
    assert q.reset_at is not None, "pace unknown: only hard work"
    _, allowed = pace_status(rule, q.reset_at, NOW)
    assert q.used_pct <= allowed


@settings(max_examples=1000, deadline=None)
@given(worlds())
def test_review_and_privacy_constraints_hold_for_every_request(w):
    """Invariant S: a review never goes to its author; with private_local_only a private
    task never leaves the laptop. Neither is lifted by direct or override."""
    d = choose(**w)
    if d.provider is None:
        return
    if w["author"]:
        assert d.provider != w["author"]
    private = w["private"] or w["task_type"] == "private"
    if private and w["cfg"].private_local_only:
        assert d.provider in NO_QUOTA


@settings(max_examples=700, deadline=None)
@given(worlds())
def test_rework_promotion_only_reorders(w):
    """Invariant W: promoting a class to strong accounts changes the order, never the
    admissible set: the pick with promotion also passes every limit without it."""
    d = choose(**w)
    if d.provider is None:
        return
    plain = w | {"ctx": Context(now=NOW, api_spent=w["ctx"].api_spent)}
    cfg = w["cfg"]
    only = RouterConfig(
        routes={t: [d.provider] for t in cfg.routes},
        providers=cfg.providers,
        private_local_only=cfg.private_local_only,
    )
    assert choose(**(plain | {"cfg": only})).provider == d.provider


@settings(max_examples=700, deadline=None)
@given(worlds())
def test_direct_request_is_never_worse_than_background(w):
    """Monotonicity: whatever background work could get, a direct request gets too."""
    back = choose(**(w | {"direct": False, "override": False}))
    if back.provider is not None:
        assert choose(**(w | {"direct": True})).provider is not None


# --- config: the reserve is only a bound if stop <= 100 --------------------------


def test_account_stop_above_100_is_rejected(tmp_path):
    # stop 150 / reserve 20 put the platform's line at 130%: past 100%, so the
    # owner's reserve would be fully usable by the platform.
    p = tmp_path / "router.toml"
    p.write_text("[accounts.chatgpt]\nstop_at_weekly_pct = 150\nreserve_pct = 20\n")
    with pytest.raises(ValueError, match="stop_at_weekly_pct"):
        load_config(p)


@settings(max_examples=300, deadline=None)
@given(stop=st.floats(0, 300), reserve=st.floats(0, 300), kind=st.sampled_from(["subscription"]))
def test_loaded_subscription_accounts_keep_a_real_reserve(tmp_path_factory, stop, reserve, kind):
    p = tmp_path_factory.mktemp("cfg") / "router.toml"
    p.write_text(
        f'[accounts.x]\nkind = "{kind}"\nstop_at_weekly_pct = {stop!r}\nreserve_pct = {reserve!r}\n'
    )
    try:
        rule = load_config(p).rule("x")
    except ValueError:
        return
    assert 0 <= rule.reserve_pct < rule.stop_at_weekly_pct <= 100


# --- a week, worst case: how far past the line can the platform go? -------------


def _week(seed: int, c_max: float, line: float, owner_rate: float) -> tuple[float, float]:
    """Serial platform work with a fresh reading before each dispatch (router.guarded),
    while the owner uses the same pool at random. Returns (highest reading at which a
    platform task started, total usage the platform itself caused)."""
    rng = random.Random(seed)
    rule = ProviderRule(stop_at_weekly_pct=70, reserve_pct=70 - line, tier="strong")
    cfg = RouterConfig(providers={"chatgpt": rule}, routes={t: ["chatgpt"] for t in TASKS})
    used, platform, start_max, t = 0.0, 0.0, -1.0, NOW
    reset = NOW + timedelta(days=7)
    while t < reset:
        used = min(100.0, used + rng.uniform(0, owner_rate))  # the owner's own use
        q = {("chatgpt", "weekly"): Quota(used, reset_at=reset)}
        if choose("chat", q, cfg, ctx=Context(now=t)).provider:
            start_max = max(start_max, used)
            cost = rng.uniform(0, c_max)
            used, platform = min(100.0, used + cost), platform + cost
        t += timedelta(minutes=10)
    return start_max, platform


@pytest.mark.parametrize("owner_rate", [0.0, 0.02, 0.2])
@pytest.mark.parametrize("seed", range(10))
def test_serial_overshoot_is_at_most_one_task(seed, owner_rate):
    """Theorem O: with a fresh reading per dispatch and one task at a time, the
    platform starts work only below its line L = stop - reserve, so what it consumes
    itself is < L + c_max, however much the owner uses (c_max = largest task)."""
    c_max, line = 3.0, 50.0
    start_max, platform = _week(seed, c_max, line, owner_rate)
    assert start_max < line
    assert platform < line + c_max


def test_pace_line_is_a_bound_on_the_slack():
    # allowed(t) = budget * min(1, t/7d + 0.15): at the start of the week 15% of the
    # budget, never more than the budget.
    rule = ProviderRule(stop_at_weekly_pct=70, reserve_pct=20, pace=True)
    reset = NOW + timedelta(days=7)
    budget, at_start = pace_status(rule, reset, NOW)
    assert budget == 50
    assert at_start == pytest.approx(50 * PACE_SLACK)
    _, at_end = pace_status(rule, reset, reset)
    assert at_end == budget
