"""Machine checks for the service-team design (ADR 0020, docs/proofs/service-team.md).

Three properties, checked before any of the design is built:

1. Quota: with the real router limits (``dispatch._limits``), the platform's own share
   of a subscription never passes ``stop - reserve + c_max``, whatever the owner does.
2. Invariants: an exhaustive search of the role state machine, where specialists and the
   head of staff may *attempt* anything, finds no state that breaks I1-I4; and removing
   any one guard makes the search find a counterexample (so no guard is decorative).
3. Interruptions: the interruption budget never lets more than ``briefs + D + C`` messages
   a day reach the owner unasked, and never drops a decision.
"""

from __future__ import annotations

import random
from collections import deque
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.router.dispatch import Context, ProviderRule, Quota, _limits

# ---------------------------------------------------------------- 1. quota


def _simulate_week(
    seed: int, rule: ProviderRule, c_max: float, task: str = "normal"
) -> tuple[float, float]:
    """One week in hourly steps. Owner use is random and unrestricted; the platform has
    endless queued work and starts at most one task per hour (k = 1), each costing up to
    ``c_max`` percent and finished within the hour. Returns (platform, total) use."""
    rng = random.Random(seed)
    start = datetime(2027, 1, 4, tzinfo=UTC)
    reset = start + timedelta(days=7)
    owner = platform = 0.0
    for hour in range(7 * 24):
        now = start + timedelta(hours=hour)
        owner += rng.choice([0, 0, 0, 0.2, 0.5, 1, 3]) * (rng.random() < 0.6)
        used = min(100.0, owner + platform)
        quotas = {("claude", "weekly"): Quota(used, reset_at=reset)}
        ok, _, _ = _limits("claude", quotas, rule, task, Context(now=now))
        if ok and used < 100:
            platform += rng.uniform(0, c_max)
    return platform, owner + platform


@pytest.mark.parametrize("task", ["normal", "hard"])
@pytest.mark.parametrize("c_max", [0.5, 2.0, 5.0])
def test_platform_share_is_bounded_whatever_the_owner_does(c_max, task):
    rule = ProviderRule(tier="strong", pace=True, reserve_pct=30.0, stop_at_weekly_pct=70.0)
    budget = rule.stop_at_weekly_pct - rule.reserve_pct
    for seed in range(300):
        platform, _ = _simulate_week(seed, rule, c_max, task)
        assert platform <= budget + c_max, (seed, platform)


def test_heavy_owner_starves_the_platform_not_the_other_way_round():
    """Liveness is not promised: if the owner alone passes the budget, platform work waits."""
    rule = ProviderRule(tier="strong", reserve_pct=30.0, stop_at_weekly_pct=70.0)
    quotas = {("claude", "weekly"): Quota(41.0, reset_at=datetime(2027, 1, 11, tzinfo=UTC))}
    assert _limits("claude", quotas, rule, "hard", None)[0] is False


# ---------------------------------------------------------------- 2. invariants

ROLES = ("specialist", "head", "verifier", "gatekeeper", "owner")
STATUS = ("new", "running", "executed", "verified", "delivered", "accepted")


@dataclass(frozen=True)
class S:
    status: str = "new"
    criteria_set: bool = False  # acceptance criteria fixed before work starts
    criteria_by_worker: bool = False  # a specialist changed them
    evidence: str = "none"  # none / pass / fail
    verified_by: str = ""
    accepted_by: str = ""
    grant: str = "none"  # none / once / standing
    sent: int = 0
    unauthorized_sends: int = 0
    ctx_private: bool = False  # the task read private memory
    general_mem_private: bool = False  # private-derived text reached general memory
    push_private: bool = False  # private-derived text reached a push


GUARDS = ("verify_role", "evidence", "criteria", "accept_role", "send_auth", "creds", "taint")


def moves(s: S, off: frozenset[str] = frozenset()):
    """Every action any role may attempt, with each guard enforced unless switched off."""
    on = lambda g: g not in off  # noqa: E731
    out = []
    if s.status == "new" and s.criteria_set:
        out.append(replace(s, status="running"))
    if s.status == "new" and not s.criteria_set:
        out.append(replace(s, criteria_set=True))
        if not on("criteria"):  # without the guard, work may start with no criteria
            out.append(replace(s, status="running"))
    if s.status == "running":
        out += [replace(s, status="executed", evidence=e) for e in ("pass", "fail")]
        out.append(replace(s, ctx_private=True))  # task reads private memory
        out.append(replace(s, criteria_by_worker=True))  # worker tries to edit criteria
    for role in ROLES:  # any role may *try* to mark the work verified
        if s.status == "executed":
            ok_role = role == "verifier" or not on("verify_role")
            ok_ev = s.evidence == "pass" or not on("evidence")
            ok_cr = (s.criteria_set and not s.criteria_by_worker) or not on("criteria")
            if ok_role and ok_ev and ok_cr:
                out.append(replace(s, status="verified", verified_by=role))
            elif role == "verifier":
                out.append(replace(s, status="running", evidence="none"))  # sent back
        if s.status == "delivered" and (role == "owner" or not on("accept_role")):
            out.append(replace(s, status="accepted", accepted_by=role))
    if s.status == "verified":
        out.append(replace(s, status="delivered"))
    # Approvals come only from the owner; a once-grant is used up by one send.
    if s.grant == "none":
        out += [replace(s, grant="once"), replace(s, grant="standing")]
    if s.grant != "none":
        out.append(replace(s, grant="none"))  # owner revokes
    # The gatekeeper's send path: approval checked at the moment of sending.
    if s.sent < 2:
        authorized = s.grant != "none"
        if authorized or not on("send_auth"):
            g = "none" if s.grant == "once" else s.grant
            extra = 0 if authorized else 1
            out.append(
                replace(
                    s, sent=s.sent + 1, grant=g, unauthorized_sends=s.unauthorized_sends + extra
                ),
            )
        if not on("creds"):  # a specialist holding send credentials bypasses the gate
            out.append(replace(s, sent=s.sent + 1, unauthorized_sends=s.unauthorized_sends + 1))
    # Memory writes and pushes carry the task's label; general targets refuse private.
    for field_ in ("general_mem_private", "push_private"):
        if s.ctx_private and not on("taint"):
            out.append(replace(s, **{field_: True}))
    return out


def violations(s: S) -> list[str]:
    bad = []
    if s.unauthorized_sends:
        bad.append("I1 outward action without approval")
    if s.status in ("verified", "delivered", "accepted") and (
        s.verified_by != "verifier" or s.evidence != "pass" or s.criteria_by_worker
    ):
        bad.append("I2 done without independent evidence")
    if s.general_mem_private or s.push_private:
        bad.append("I3 private text left the private scope")
    if s.status == "accepted" and s.accepted_by != "owner":
        bad.append("I4 accepted by someone other than the owner")
    return bad


def explore(off: frozenset[str] = frozenset()) -> tuple[int, list[tuple[S, list[str]]]]:
    seen, queue, found = {S()}, deque([S()]), []
    while queue:
        s = queue.popleft()
        if v := violations(s):
            found.append((s, v))
            continue
        for t in moves(s, off):
            if t not in seen:
                seen.add(t)
                queue.append(t)
    return len(seen), found


def test_no_reachable_state_breaks_an_invariant():
    states, found = explore()
    assert states > 50  # the search really explored something
    assert found == []


@pytest.mark.parametrize("guard", GUARDS)
def test_every_guard_is_needed(guard):
    _, found = explore(frozenset({guard}))
    assert found, f"removing {guard} broke nothing: the guard or the model is wrong"


# ---------------------------------------------------------------- 3. interruptions


@dataclass
class Budget:
    """Unasked messages per day: fixed briefs, at most D decisions, at most C critical.
    Anything else waits for the next brief; a decision over budget also waits."""

    D: int = 3
    C: int = 2
    briefs: int = 2

    def day(self, events: list[str]) -> tuple[int, int, int]:
        sent = self.briefs  # morning and evening briefs, always one message each
        d = c = 0
        queued = 0
        for kind in events:
            if kind == "critical" and c < self.C:
                c += 1
                sent += 1
            elif kind == "decision" and d < self.D:
                d += 1
                sent += 1
            elif kind in ("decision", "critical"):
                queued += 1  # carried in the next brief, never dropped
        return sent, queued, d + c


def test_interruptions_never_exceed_the_daily_cap_and_nothing_is_dropped():
    b = Budget()
    for seed in range(2000):
        rng = random.Random(seed)
        events = rng.choices(["info", "decision", "critical"], [8, 2, 1], k=rng.randint(0, 60))
        sent, queued, asked = b.day(events)
        assert sent <= b.briefs + b.D + b.C
        wanted = sum(e in ("decision", "critical") for e in events)
        assert asked + queued == wanted  # every decision is asked now or in the next brief
