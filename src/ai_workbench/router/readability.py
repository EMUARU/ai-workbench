"""Can each vendor's remaining quota really be read? (ADR 0017 stop rule, ADR 0022, #79)

    python -m ai_workbench.router.readability --ledger quota-daily.csv --config router.toml

Works on the quota ledger alone, so it measures what the router really had to go on.

- A *round* is one automatic reading of all vendors: ledger rows with no gap over
  ``ROUND_GAP`` between them. No rounds means the computer was off, which is nobody's
  failure and is left out.
- A vendor was *readable* in a round when its weekly window has a valid number there.
  ``unverified``, a missing row, a bad number or a window already past its reset all count
  as not readable, never as 0% (ADR 0003).
- Rounds that hold nothing but one vendor's number are readings somebody typed in; they say
  nothing about automatic reading.

A vendor is unreliable below ``[readability] min_share`` over the last ``days``. With
``max_unreliable`` or more of them the router only advises: the platform starts nothing by
itself and the owner gets the pick as a suggestion.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median

from ai_workbench.router import usage
from ai_workbench.router.dispatch import (
    CLOCK_SLACK,
    NO_QUOTA,
    SHORT_NAMES,
    RouterConfig,
    load_config,
    normalize,
)

ROUND_GAP = timedelta(minutes=10)
WINDOWS = ("weekly", "5h")

RELIABLE, UNRELIABLE, TOO_FEW = "reliable", "unreliable", "too-few"


@dataclass(frozen=True)
class Readable:
    """How often one vendor's quota could be read."""

    vendor: str
    rounds: int
    weekly: int  # rounds with a valid weekly number
    five_hour: int
    verdict: str
    why: str = ""  # what the ledger says about the latest failed round

    @property
    def share(self) -> float:
        return self.weekly / self.rounds if self.rounds else 0.0


def watched(cfg: RouterConfig) -> list[str]:
    """The subscriptions the routes may use. API accounts are held by money, not quota."""
    seen: dict[str, None] = {}
    for order in cfg.routes.values():
        for name in order:
            if name not in NO_QUOTA and cfg.rule(name).kind == "subscription":
                seen[name] = None
    return list(seen)


def _valid(row: dict, t: datetime) -> bool:
    try:
        pct = float(row.get("used_pct") or "nan")
    except ValueError:
        return False
    reset = usage._parse_time(row.get("reset_at", ""))
    return math.isfinite(pct) and 0 <= pct <= 100 and (reset is None or reset > t)


def rounds(rows: list[dict], now: datetime, days: float) -> list[list[tuple[datetime, dict]]]:
    """The automatic readings of the last ``days``, oldest first."""
    since = now - timedelta(days=days)
    timed = []
    for row in rows:
        t = usage._parse_time(row.get("date", ""))
        if t is None or not since <= t <= now + CLOCK_SLACK:
            continue
        if (row.get("purpose") or "daily") == "eval":
            continue
        timed.append((t, row))
    timed.sort(key=lambda x: x[0])
    groups: list[list[tuple[datetime, dict]]] = []
    for t, row in timed:
        if groups and t - groups[-1][-1][0] <= ROUND_GAP:
            groups[-1].append((t, row))
        else:
            groups.append([(t, row)])
    return [g for g in groups if _automatic(g)]


def _automatic(group: list[tuple[datetime, dict]]) -> bool:
    return (
        len({normalize(row.get("provider", "")) for _, row in group}) > 1
        or any(row.get("source") == "openclaw" for _, row in group)
        or any(not _valid(row, t) for t, row in group)
    )


def measure(rows: list[dict], now: datetime, cfg: RouterConfig) -> list[Readable]:
    groups = rounds(rows, now, cfg.readable_days)
    out = []
    for vendor in watched(cfg):
        got = dict.fromkeys(WINDOWS, 0)
        why = ""
        for group in groups:
            mine = [(t, r) for t, r in group if normalize(r.get("provider", "")) == vendor]
            for window in WINDOWS:
                cells = [(t, r) for t, r in mine if r.get("window", "").strip().lower() == window]
                # The last one decides, as in the router.
                if cells and _valid(cells[-1][1], cells[-1][0]):
                    got[window] += 1
                elif window == "weekly":
                    why = (cells[-1][1].get("source") if cells else "") or "帳本沒有這家的讀數"
        n = len(groups)
        if n < cfg.readable_min_rounds:
            verdict = TOO_FEW
        else:
            verdict = RELIABLE if got["weekly"] >= cfg.readable_min_share * n else UNRELIABLE
        out.append(Readable(vendor, n, got["weekly"], got["5h"], verdict, why))
    return out


def advisory_reason(rows: list[dict], now: datetime, cfg: RouterConfig) -> str:
    """Why the router may only advise right now, or "" when it may dispatch."""
    if cfg.advisory == "on":
        return "設定為只給建議"
    if cfg.advisory == "off":
        return ""
    bad = [r.vendor for r in measure(rows, now, cfg) if r.verdict == UNRELIABLE]
    if len(bad) < cfg.max_unreliable:
        return ""
    names = "、".join(SHORT_NAMES.get(v, v) for v in bad)
    return f"{names} 的額度讀不穩，先只給建議"


def interval_min(rows: list[dict], now: datetime, days: float) -> float | None:
    """Median minutes between two rounds."""
    starts = [g[0][0] for g in rounds(rows, now, days)]
    gaps = [(b - a).total_seconds() / 60 for a, b in zip(starts, starts[1:], strict=False)]
    return median(gaps) if gaps else None


def report(rows: list[dict], now: datetime, cfg: RouterConfig) -> str:
    words = {RELIABLE: "讀得穩", UNRELIABLE: "讀不穩", TOO_FEW: "資料還不夠"}
    out = [f"最近 {cfg.readable_days:g} 天自動讀額度的結果："]
    for r in measure(rows, now, cfg):
        name = SHORT_NAMES.get(r.vendor, r.vendor)
        line = (
            f"・{name}：{words[r.verdict]}，每週額度 {r.rounds} 次讀到 {r.weekly} 次"
            f"（{r.share:.0%}），5 小時額度 {r.five_hour} 次"
        )
        if r.why and r.verdict != RELIABLE:
            line += f"；最近一次讀不到：{usage._one_line(r.why)}"
        out.append(line)
    every = interval_min(rows, now, cfg.readable_days)
    limit = cfg.stale_hours * 60
    if every is not None and every > limit:
        out.append(
            f"・兩次讀數隔 {every:.0f} 分鐘，但讀數 {limit:g} 分鐘就過期："
            f"約 {1 - limit / every:.0%} 的時間沒有可用讀數，把 usage_refresh_min 調小"
        )
    reason = advisory_reason(rows, now, cfg)
    out.append(f"分派：{'只給建議（' + reason + '）' if reason else '可以自動派工'}")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.readability")
    p.add_argument("--ledger", default="ledger/quota-daily.csv")
    p.add_argument("--config", help="router.toml (defaults built in when omitted)")
    args = p.parse_args(argv)
    ledger = Path(args.ledger)
    if not ledger.exists():
        print(f"找不到帳本：{ledger}", file=sys.stderr)
        return 3
    cfg = load_config(Path(args.config)) if args.config else RouterConfig()
    print(report(usage._rows(ledger), datetime.now(UTC), cfg))
    return 0


if __name__ == "__main__":
    sys.exit(main())
