# 0010. Pace the strong model's quota and keep a reserve for the owner

- Status: Accepted (2026-12-12). Narrows ADR 0003 for the owner's own requests.

## Context

Sending work to cheaper models first and escalating on failure saves money, but escalations can burn the strong model's weekly quota early, leaving nothing for the owner.

## Decision

- Strong subscription accounts are paced over the week, and a reserve (30% in the template) is never used by the platform.
- Task types that often need rework on non-strong models go straight to a strong model.
- These are limits on the platform's own background work. The owner's direct requests, and "這個重要，現在就做" (logged), are not held back by them; only hard limits are (quota shown as used up, API cap).
- When blocked, the owner gets one-line options with remaining quota, reset time, quality and cost, recommended first.

## Consequences

- In a synthetic week the strong model never hit its stop line and 35–39% was left for the owner, versus 17–24% before. Real-ledger check is pending.
- Unknown readings still never start background work (ADR 0003); they do not block the owner's direct request.

## Update (2026-12-26)

The check on real use is still open, for a plain reason: automatic dispatch to Claude has never been switched on, so pacing has had nothing to pace. It is checked in the first two weeks after that switch (#15 in the private repo).
