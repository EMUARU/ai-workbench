"""How often the secretary can interrupt the owner, as bounds (#71, docs/secretary.md).

Q = quiet minutes per night, I = check-in interval, A = ack timeout, N = max items per push.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.engine import Secretary, State, in_quiet_hours
from ai_workbench.secretary.model import Item, Urgency

CFG = SecretaryConfig()  # 23:00-08:00 Asia/Taipei, every 30 min, ack 90 min, 5 per push
UNCAPPED = SecretaryConfig(max_interrupts_per_day=0, max_critical_per_day=0)
DAY = datetime(2026, 12, 18, 16, 0, tzinfo=UTC)  # 00:00 Taipei

items = st.lists(
    st.builds(
        Item,
        source=st.sampled_from(["github", "mail", "calendar", "quota"]),
        key=st.sampled_from([str(i) for i in range(12)]),
        title=st.just("t"),
        urgency=st.sampled_from(list(Urgency)),
    ),
    max_size=15,
)


@settings(max_examples=300, deadline=None)
@given(st.integers(0, 24 * 60 - 1))
def test_quiet_hours_match_the_clock(minute):
    now = DAY + timedelta(minutes=minute)  # local = minute after midnight
    local = minute
    assert in_quiet_hours(CFG, now) == (local >= 23 * 60 or local < 8 * 60)


@settings(max_examples=200, deadline=None)
@given(
    stream=st.lists(items, min_size=1, max_size=48),
    acks=st.lists(st.booleans(), min_size=48, max_size=48),
)
def test_a_day_of_checkins_stays_within_bounds(stream, acks):
    """Over 24 hours of check-ins every I minutes, with random items and the agent
    sometimes failing to ack:

    - each push shows at most N items, all CRITICAL during quiet hours;
    - an acked item (same source, key, urgency) is never pushed again that day;
    - an unacked item comes back no sooner than A minutes later, so at most
      ceil(24h / A) times a day, and at most ceil(Q / A) + 1 times in one night.
    """
    sec = Secretary(CFG, State())
    told_at: dict[str, list[datetime]] = {}
    acked: set[str] = set()
    for k in range(48):
        now = DAY + timedelta(minutes=30 * k)
        out = sec.checkin(stream[k % len(stream)], now)
        if not out["fire"]:
            continue
        fps = _fps(sec, out["batch"])
        batch = stream[k % len(stream)]
        shown = list({i.fingerprint: i for i in batch if i.fingerprint in fps}.values())
        assert out["count"] <= CFG.max_items_per_push
        if out["quiet"]:
            assert all(i.urgency == Urgency.CRITICAL for i in shown)
        for i in shown:
            assert i.fingerprint not in acked
            times = told_at.setdefault(i.fingerprint, [])
            if times:
                assert now - times[-1] > timedelta(minutes=CFG.ack_timeout_min)
            times.append(now)
        if acks[k]:
            sec.ack(out["batch"], now)
            acked |= {i.fingerprint for i in shown}
    per_day = math.ceil(24 * 60 / CFG.ack_timeout_min)
    assert all(len(t) <= per_day for t in told_at.values())


def test_duplicate_items_take_one_slot():
    # Two sources (or one source twice) reporting the same thing must not push it
    # twice or crowd out other items from the N slots.
    dup = Item("mail", "m1", "同一封信", Urgency.URGENT)
    other = [Item("github", str(i), f"#{i}", Urgency.NORMAL) for i in range(4)]
    out = Secretary(CFG, State()).checkin([dup, dup, *other], DAY + timedelta(hours=10))
    assert out["count"] == 5 and out["more"] == 0
    assert out["message"].count("同一封信") == 1


def _fps(sec: Secretary, batch: str) -> set[str]:
    return set(sec.state.pending[batch]["fps"])


def test_worst_night_for_one_unacked_critical_item():
    """Agent never acks: the same critical alert repeats every ceil(A/I)*I minutes.
    Default: 9 h quiet, re-offered after > 90 min, check-ins every 30 -> every 120 min,
    so at most 5 pushes in one night (23:00, 01:00, 03:00, 05:00, 07:00).
    This is the repeat bound alone, so the daily cap (#100) is off here (0 and 0)."""
    sec = Secretary(UNCAPPED, State())
    alert = [Item("platform", "gateway-down", "Gateway 停了", Urgency.CRITICAL)]
    start = DAY - timedelta(hours=1)  # 23:00 Taipei
    fires = [
        k
        for k in range(18)  # 23:00 .. 07:30
        if sec.checkin(alert, start + timedelta(minutes=30 * k))["fire"]
    ]
    assert len(fires) == 5
    assert all(b - a == 4 for a, b in zip(fires, fires[1:], strict=False))


def test_worst_night_with_the_default_daily_cap():
    """With the default cap (#100, C = 2 critical check-ins per local day) the same
    never-acked alert fires at 23:00 (day 1 budget), then 01:00 and 03:00 (day 2),
    and stays held after that: at most C + 1 pushes across one night."""
    sec = Secretary(CFG, State())
    alert = [Item("platform", "gateway-down", "Gateway 停了", Urgency.CRITICAL)]
    start = DAY - timedelta(hours=1)  # 23:00 Taipei
    fires = [
        k
        for k in range(18)  # 23:00 .. 07:30
        if sec.checkin(alert, start + timedelta(minutes=30 * k))["fire"]
    ]
    assert fires == [0, 4, 8]
    assert len(fires) <= CFG.max_critical_per_day + 1
