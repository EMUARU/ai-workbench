"""``python -m ai_workbench.router TASK_TYPE`` prints where a task would go.

python -m ai_workbench.router hard --ledger quota-daily.csv --config router.toml
python -m ai_workbench.router review --author codex --json
python -m ai_workbench.router chat --refused-by chatgpt --request "..." --profile p.json

Exit codes: 0 dispatched, 2 nobody may be dispatched automatically (ask the owner),
3 the ledger file is missing.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.router import usage
from ai_workbench.router.dispatch import (
    TASK_TYPES,
    Lane,
    RouterConfig,
    build_context,
    latest_quota,
    load_config,
    load_lane,
    reroute_after_refusal,
    route,
)

OVERRIDES_FILE = "overrides.csv"  # every "現在就做" past the platform's own limits
LANE_KIND = "lane"  # spend.csv rows of this kind count toward the lane's monthly cap


def lane_spent(spend_path: Path, month: str) -> float:
    """This month's platform ``kind = lane`` spend, all lane providers together.

    The cap belongs to the lane, not to one provider: pointing the lane at another
    provider mid-month must not start a fresh US$5. A negative, unreadable or
    infinite amount reads as the cap reached (same rule as API accounts).
    """
    total = 0.0
    for row in usage._rows(spend_path):
        if row.get("month") != month or row.get("kind") != LANE_KIND:
            continue
        if (row.get("scope") or "platform").strip() != "platform":
            continue  # the owner's own spend never counts toward the platform's lane cap
        try:
            amount = float(row.get("amount_usd") or 0)
        except ValueError:
            return float("inf")  # unreadable amount: treat the cap as reached
        if not math.isfinite(amount) or amount < 0:
            return float("inf")
        total += amount
    return total


def log_override(path: Path, now: datetime, d) -> None:
    import csv

    new = not path.exists() or path.stat().st_size == 0
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["date", "task_type", "provider", "reason"])
        w.writerow([now.isoformat(timespec="minutes"), d.task_type, d.provider, d.reason])


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router")
    p.add_argument("task_type", choices=TASK_TYPES)
    p.add_argument("--ledger", default="ledger/quota-daily.csv")
    p.add_argument("--config", help="router.toml (defaults built in when omitted)")
    p.add_argument("--author", help="for reviews: the provider that wrote the work")
    p.add_argument("--private", action="store_true", help="the task carries private data")
    p.add_argument(
        "--direct", action="store_true", help="the owner asked for this themself (not background)"
    )
    p.add_argument(
        "--override",
        action="store_true",
        help="the owner said 這個重要，現在就做: past the platform's own limits, logged",
    )
    p.add_argument("--refused-by", action="append", help="reroute: provider(s) that refused")
    p.add_argument("--request", help="reroute: the request text (or pipe it on stdin)")
    p.add_argument("--profile", help="reroute: refusal profile JSON from evals.refusal")
    p.add_argument("--spend", help="spend.csv (default: next to the ledger)")
    p.add_argument("--tz", default="Asia/Taipei", help="time zone of the spend ledger months")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.task_type == "review" and not args.author:
        p.error("review needs --author (the provider that wrote the work)")
    ledger = Path(args.ledger)
    if not ledger.exists():
        print(f"找不到帳本：{ledger}（用 --ledger 指定 quota-daily.csv）", file=sys.stderr)
        return 3
    cfg = load_config(Path(args.config)) if args.config else RouterConfig()
    now = datetime.now(UTC)
    spend = Path(args.spend) if args.spend else ledger.with_name("spend.csv")
    if args.refused_by:
        if args.request is not None:
            request = args.request
        else:
            request = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
        profile = {}
        if args.profile:
            profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
        lane = load_lane(Path(args.config)) if args.config else Lane()
        month = now.astimezone(ZoneInfo(args.tz)).strftime("%Y-%m")
        spent = lane_spent(spend, month)
        quotas = latest_quota(usage._rows(ledger), now, cfg.stale_hours)
        ctx = build_context(ledger, now, cfg, args.tz, spend)
        lifted = ctx.advisory and (args.direct or args.override)  # the owner asked for it
        d = reroute_after_refusal(
            args.task_type,
            request,
            args.refused_by,
            quotas,
            profile,
            replace(cfg, advisory="off") if lifted else cfg,
            lane,
            spent,
            args.author,
            args.private,
            replace(ctx, advisory="") if lifted else ctx,
        )
        if lifted and args.override and d.provider:
            d = replace(d, override=True, notify=True)
    else:
        d = route(
            args.task_type,
            ledger,
            now,
            cfg,
            args.author,
            args.private,
            args.direct,
            args.override,
            spend,
            args.tz,
        )
    if d.override:
        log_override(ledger.with_name(OVERRIDES_FILE), now, d)
    if args.json:
        out = {
            "task_type": d.task_type,
            "provider": d.provider,
            "reason": d.reason,
            "skipped": d.skipped,
            "notify": d.notify,
            "override": d.override,
            "options": d.options,
            "line": d.line(),
        }
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(d.line())
    return 0 if d.provider else 2


if __name__ == "__main__":
    sys.exit(main())
