"""Simulate a week of dispatch: does cheap-first work burn the strong account early?

Two policies over the same synthetic week (fixed seed, so runs are repeatable):

* ``baseline`` — no pacing, no rework promotion: weak first, redo on the strong account
  when the weak result needs rework.
* ``paced`` — the router as configured: strong accounts paced over the week with an
  owner reserve, task classes with high rework go straight to the strong account.

Costs are percent of each account's weekly quota per task and are assumptions to
tune from the ledger (see --help). The owner also uses the strong account directly
every day; the question is how much of it is left for them, and when.

python scripts/simulate_router.py
"""

from __future__ import annotations

import argparse
import random
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from ai_workbench.router.dispatch import Context, ProviderRule, Quota, RouterConfig, choose

START = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
RESET = START + timedelta(days=7)
# tasks per day by type, and how often a non-strong result needs rework
DEMAND = {"chat": 20, "research": 4, "engineering": 8, "writing": 3, "hard": 2}
REWORK = {"chat": 0.05, "research": 0.1, "engineering": 0.45, "writing": 0.15, "hard": 0.6}
ROUTES = {
    "chat": ["chatgpt", "claude"],
    "research": ["chatgpt", "claude"],
    "engineering": ["chatgpt", "claude"],
    "writing": ["chatgpt", "claude"],
    "hard": ["claude", "chatgpt"],
}


def run(policy: str, args) -> dict:
    rng = random.Random(args.seed)  # noqa: S311 - a repeatable simulation, not crypto
    paced = policy == "paced"
    strong = ProviderRule(tier="strong", reserve_pct=args.reserve if paced else 0, pace=paced)
    cfg = RouterConfig(
        routes=dict(ROUTES) | {"review": ["claude"], "private": ["chatgpt"]},
        providers={"chatgpt": ProviderRule(), "claude": strong},
        rework_threshold=0.3 if paced else 2.0,  # 2.0 = never promote
    )
    used = {"chatgpt": 0.0, "claude": 0.0}
    cost = {"chatgpt": args.weak_cost, "claude": args.strong_cost}
    history: dict[str, list[bool]] = {t: [] for t in DEMAND}
    claude_out_at = None
    hard_unserved = owner_blocked_hours = 0
    for hour in range(7 * 24):
        now = START + timedelta(hours=hour)
        if 8 <= now.hour < 23:  # the owner's own direct use of the strong account
            used["claude"] = min(100.0, used["claude"] + args.owner_per_day / 15)
        if used["claude"] >= 100 - 1e-9:
            owner_blocked_hours += 8 <= now.hour < 23
        for task, per_day in DEMAND.items():
            n = per_day / 24
            count = int(n) + (rng.random() < n - int(n))
            for _ in range(count):
                quotas = {
                    (p, "weekly"): Quota(min(u, 100.0), reset_at=RESET) for p, u in used.items()
                }
                recent = history[task][-20:]
                rework = {task: (sum(recent), len(recent))}
                d = choose(task, quotas, cfg, ctx=Context(now=now, rework=rework))
                if d.provider is None:
                    hard_unserved += task == "hard"
                    continue
                used[d.provider] += cost[d.provider]
                if cfg.rule(d.provider).tier != "strong":
                    bad = rng.random() < REWORK[task]
                    history[task].append(bad)
                    if bad:  # redone on the strong account if it may still take work
                        quotas[("claude", "weekly")] = Quota(
                            min(used["claude"], 100.0), reset_at=RESET
                        )
                        redo = choose("hard", quotas, replace(cfg), ctx=Context(now=now))
                        if redo.provider == "claude":
                            used["claude"] += cost["claude"]
        if claude_out_at is None and used["claude"] >= strong.stop_at_weekly_pct:
            claude_out_at = now
    return {
        "policy": policy,
        "strong_used_pct": round(used["claude"], 1),
        "weak_used_pct": round(used["chatgpt"], 1),
        "strong_hit_stop": f"{(claude_out_at - START) / timedelta(days=1):.1f} days into the week"
        if claude_out_at
        else "never",
        "hard_unserved": hard_unserved,
        "strong_left_for_owner_at_end": round(max(0.0, 100 - used["claude"]), 1),
        "owner_blocked_hours": owner_blocked_hours,
    }


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--strong-cost", type=float, default=1.2, help="%% of weekly per task")
    p.add_argument("--weak-cost", type=float, default=0.25, help="%% of weekly per task")
    p.add_argument("--owner-per-day", type=float, default=3.0, help="owner's own %% per day")
    p.add_argument("--reserve", type=float, default=20.0, help="owner reserve %%")
    p.add_argument("--seed", type=int, default=7)
    args = p.parse_args()
    for policy in ("baseline", "paced"):
        print(run(policy, args))


if __name__ == "__main__":
    main()
