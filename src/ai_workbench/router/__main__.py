"""``python -m ai_workbench.router TASK_TYPE`` prints where a task would go.

python -m ai_workbench.router hard --ledger quota-daily.csv --config router.toml
python -m ai_workbench.router review --author codex --json

Exit codes: 0 dispatched, 2 nobody may be dispatched automatically (ask the owner),
3 the ledger file is missing.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from ai_workbench.router.dispatch import TASK_TYPES, RouterConfig, load_config, route


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router")
    p.add_argument("task_type", choices=TASK_TYPES)
    p.add_argument("--ledger", default="ledger/quota-daily.csv")
    p.add_argument("--config", help="router.toml (defaults built in when omitted)")
    p.add_argument("--author", help="for reviews: the provider that wrote the work")
    p.add_argument("--private", action="store_true", help="the task carries private data")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    if args.task_type == "review" and not args.author:
        p.error("review needs --author (the provider that wrote the work)")
    ledger = Path(args.ledger)
    if not ledger.exists():
        print(f"找不到帳本：{ledger}（用 --ledger 指定 quota-daily.csv）", file=sys.stderr)
        return 3
    cfg = load_config(Path(args.config)) if args.config else RouterConfig()
    d = route(args.task_type, ledger, datetime.now(UTC), cfg, args.author, args.private)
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
