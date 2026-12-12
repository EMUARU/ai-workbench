"""How dispatched work turned out, so cheap models don't cost twice.

``ledger/outcomes.csv`` gets one row per finished dispatched task:
``date, task_type, account, outcome`` with outcome

* ``ok`` — accepted as is,
* ``rework`` — had to be redone or fixed by another model,
* ``escalated`` — handed to a stronger account after failing.

``rework_rates`` counts rework + escalated on non-strong accounts per task type; the
router sends a type straight to strong accounts once that rate passes the threshold
(``[rework]`` in router.toml), because doing it twice burns the strong quota anyway.

python -m ai_workbench.router.outcomes record engineering chatgpt rework
python -m ai_workbench.router.outcomes stats --config router.toml
"""

from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.router.dispatch import (
    TASK_TYPES,
    RouterConfig,
    load_config,
    normalize,
)
from ai_workbench.router.usage import _parse_time, _rows

OUTCOMES_FILE = "outcomes.csv"
FIELDS = ["date", "task_type", "account", "outcome"]
OUTCOMES = ("ok", "rework", "escalated")


def record(path: Path, now: datetime, task_type: str, account: str, outcome: str) -> dict:
    if task_type not in TASK_TYPES:
        raise ValueError(f"unknown task type {task_type!r}")
    if outcome not in OUTCOMES:
        raise ValueError(f"outcome must be one of {OUTCOMES}")
    row = {
        "date": now.astimezone(UTC).isoformat(timespec="minutes"),
        "task_type": task_type,
        "account": normalize(account),
        "outcome": outcome,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow(row)
    return row


def load(path: Path) -> list[dict]:
    return _rows(path)


def rework_rates(
    rows: list[dict], cfg: RouterConfig, now: datetime, days: int = 30
) -> dict[str, tuple[int, int]]:
    """task_type -> (rework + escalated, total) on non-strong accounts in the last days."""
    since = now - timedelta(days=days)
    out: dict[str, tuple[int, int]] = {}
    for r in rows:
        t = _parse_time(r.get("date", ""))
        outcome = (r.get("outcome") or "").strip()
        if t is None or t < since or t > now or outcome not in OUTCOMES:
            continue
        if cfg.rule(normalize(r.get("account") or "")).tier == "strong":
            continue
        task = (r.get("task_type") or "").strip()
        bad, total = out.get(task, (0, 0))
        out[task] = (bad + (outcome != "ok"), total + 1)
    return out


def default_ledger() -> Path:
    return Path(os.environ.get("AI_WORKBENCH_LEDGER") or "ledger/quota-daily.csv")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.outcomes")
    p.add_argument("--ledger", help="quota-daily.csv; outcomes.csv sits next to it")
    p.add_argument("--config", help="router.toml (for account tiers)")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record")
    r.add_argument("task_type", choices=TASK_TYPES)
    r.add_argument("account")
    r.add_argument("outcome", choices=OUTCOMES)
    sub.add_parser("stats")
    args = p.parse_args(argv)
    ledger = Path(args.ledger) if args.ledger else default_ledger()
    path = ledger.with_name(OUTCOMES_FILE)
    now = datetime.now(UTC)
    cfg = load_config(Path(args.config)) if args.config else RouterConfig()
    if args.cmd == "record":
        record(path, now, args.task_type, args.account, args.outcome)
        print(f"已記錄：{args.task_type} / {args.account} / {args.outcome}")
        return 0
    rates = rework_rates(load(path), cfg, now, cfg.rework_days)
    if not rates:
        print(f"最近 {cfg.rework_days} 天沒有非強模型的派工結果")
        return 0
    for task, (bad, total) in sorted(rates.items()):
        rate = bad / total
        promoted = total >= cfg.rework_min_samples and rate >= cfg.rework_threshold
        tail = "→ 直接給強模型" if promoted else ""
        if total < cfg.rework_min_samples:
            tail = f"（樣本少於 {cfg.rework_min_samples}，還不判斷）"
        print(f"{task}：非強模型 {total} 件，返工 {bad} 件（{rate:.0%}）{tail}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
