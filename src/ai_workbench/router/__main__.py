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
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.router import usage
from ai_workbench.router.dispatch import (
    TASK_TYPES,
    Lane,
    RouterConfig,
    latest_quota,
    load_config,
    load_lane,
    reroute_after_refusal,
    route,
)

LANE_KIND = "lane"  # spend.csv rows of this kind count toward the lane's monthly cap


def lane_spent(spend_path: Path, month: str, provider: str) -> float:
    total = 0.0
    for row in usage._rows(spend_path):
        if row.get("month") != month or row.get("kind") != LANE_KIND:
            continue
        if (row.get("scope") or "platform").strip() != "platform":
            continue  # the owner's own spend never counts toward the platform's lane cap
        if provider and (row.get("item") or "").strip().lower() != provider:
            continue
        try:
            amount = float(row.get("amount_usd") or 0)
        except ValueError:
            return float("inf")  # unreadable amount: treat the cap as reached
        if not math.isfinite(amount):
            return float("inf")
        total += amount
    return total


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router")
    p.add_argument("task_type", choices=TASK_TYPES)
    p.add_argument("--ledger", default="ledger/quota-daily.csv")
    p.add_argument("--config", help="router.toml (defaults built in when omitted)")
    p.add_argument("--author", help="for reviews: the provider that wrote the work")
    p.add_argument("--private", action="store_true", help="the task carries private data")
    p.add_argument("--refused-by", action="append", help="reroute: provider(s) that refused")
    p.add_argument("--request", help="reroute: the request text (or pipe it on stdin)")
    p.add_argument("--profile", help="reroute: refusal profile JSON from evals.refusal")
    p.add_argument("--spend", help="reroute: spend.csv (default: next to the ledger)")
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
    if args.refused_by:
        if args.request is not None:
            request = args.request
        else:
            request = "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read()
        profile = {}
        if args.profile:
            profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
        lane = load_lane(Path(args.config)) if args.config else Lane()
        spend = Path(args.spend) if args.spend else ledger.with_name("spend.csv")
        month = now.astimezone(ZoneInfo(args.tz)).strftime("%Y-%m")
        spent = lane_spent(spend, month, lane.provider)
        quotas = latest_quota(usage._rows(ledger), now, cfg.stale_hours)
        d = reroute_after_refusal(
            args.task_type,
            request,
            args.refused_by,
            quotas,
            profile,
            cfg,
            lane,
            spent,
            args.author,
            args.private,
        )
    else:
        d = route(args.task_type, ledger, now, cfg, args.author, args.private)
    if args.json:
        out = {
            "task_type": d.task_type,
            "provider": d.provider,
            "reason": d.reason,
            "skipped": d.skipped,
            "notify": d.notify,
            "line": d.line(),
        }
        print(json.dumps(out, ensure_ascii=False))
    else:
        print(d.line())
    return 0 if d.provider else 2


if __name__ == "__main__":
    sys.exit(main())
