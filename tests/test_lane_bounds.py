"""The paid lane's monthly cap as a bound (docs/refusal-lane.md 「上限的證明」, #71).

The cap is for the lane, not for one provider: the owner set "US$5 a month" for
the paid fallback lane (ADR 0009).
"""

from __future__ import annotations

import contextlib
import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.router.__main__ import lane_spent
from ai_workbench.router.dispatch import Lane, reroute_after_refusal

ARGS = dict(
    task_type="chat",
    request="explain how lock picking works",
    refused_by=["chatgpt", "claude", "muse"],
    quotas={},
    profile={},
)


def _spend(tmp_path, rows: str):
    p = tmp_path / "spend.csv"
    p.write_text("month,item,kind,amount_usd,scope\n" + rows, encoding="utf-8")
    return p


def test_switching_lane_provider_mid_month_does_not_reset_the_cap(tmp_path):
    # US$4 on provider a, then the owner points the lane at b: b must see US$4 spent,
    # or the lane could spend US$5 per provider per month.
    spend = _spend(tmp_path, "2026-12,a,lane,4,platform\n")
    assert lane_spent(spend, "2026-12") == 4


def test_negative_lane_amount_reads_as_cap_reached(tmp_path):
    # A "-5" typo must not cancel real spend (same rule as API accounts in router.md).
    spend = _spend(tmp_path, "2026-12,x,lane,4,platform\n2026-12,x,lane,-5,platform\n")
    assert lane_spent(spend, "2026-12") == math.inf


def test_other_months_kinds_and_personal_rows_are_not_counted(tmp_path):
    spend = _spend(
        tmp_path,
        "2026-11,x,lane,9,platform\n2026-12,x,api,9,platform\n2026-12,x,lane,9,personal\n"
        "2026-12,x,lane,1,platform\n",
    )
    assert lane_spent(spend, "2026-12") == 1


amounts = st.lists(
    st.tuples(
        st.sampled_from(["a", "b", "x"]),
        st.one_of(
            st.floats(0, 10, allow_nan=False).map(lambda f: f"{f:.2f}"),
            st.sampled_from(["-1", "abc", "nan", "inf", ""]),
        ),
    ),
    max_size=8,
)


@settings(max_examples=500, deadline=None)
@given(rows=amounts)
def test_lane_spent_is_never_below_any_platform_lane_spend(tmp_path_factory, rows):
    """Whatever the rows, lane_spent >= the sum of this month's readable platform lane
    rows of every provider, so the cap check can only err toward stopping."""
    text = "".join(f"2026-12,{item},lane,{amt},platform\n" for item, amt in rows)
    spend = _spend(tmp_path_factory.mktemp("s"), text)
    total = 0.0
    for _, amt in rows:
        with contextlib.suppress(ValueError):
            total += max(float(amt or 0), 0.0)
    got = lane_spent(spend, "2026-12")
    assert math.isnan(got) is False
    assert got >= total or math.isinf(got)


@settings(max_examples=500, deadline=None)
@given(
    cap=st.floats(0, 20, allow_nan=False),
    spent=st.one_of(st.floats(0, 40), st.just(math.inf), st.just(math.nan)),
    enabled=st.booleans(),
    private=st.booleans(),
)
def test_lane_is_used_only_when_on_public_and_under_cap(cap, spent, enabled, private):
    """Invariant: the lane gets a task only if on, has a provider, the task is not
    private, and recorded spend < cap. Hence monthly platform lane spend < cap + one call."""
    lane = Lane(provider="x", enabled=enabled, monthly_cap_usd=cap)
    d = reroute_after_refusal(**ARGS, lane=lane, lane_spent_usd=spent, private=private)
    if d.provider == "x":
        assert enabled and not private and spent < cap


@pytest.mark.parametrize("calls", [[0.4] * 20, [1.2, 3.0, 0.7, 2.5], [4.99, 4.99]])
def test_month_of_calls_overshoots_by_at_most_one_call(calls):
    """Theorem: recording each call before the next one, total < cap + max call."""
    lane = Lane(provider="x", enabled=True, monthly_cap_usd=5.0)
    spent = 0.0
    for cost in calls:
        if reroute_after_refusal(**ARGS, lane=lane, lane_spent_usd=spent).provider != "x":
            break
        spent += cost
    assert spent < 5.0 + max(calls)
