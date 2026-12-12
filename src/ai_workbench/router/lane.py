"""Owner's switch for the paid low-restriction lane.

python -m ai_workbench.router.lane status --config router.toml
python -m ai_workbench.router.lane on  --config router.toml [--cap 5] [--provider NAME]
python -m ai_workbench.router.lane off --config router.toml

The lane is off by default. When on, the router uses it only after every
subscription model refused a legal request, and stops once this month's
``kind = lane`` rows in spend.csv reach the cap (see ``router.__main__.lane_spent``).
The file is edited in place so comments and other sections stay as they are.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.router.dispatch import Lane, lane_from_text, load_lane, normalize

SECTION = "[lanes.low_restriction]"
DEFAULT_CAP_USD = 5.0
_HEADER = re.compile(r"^\s*\[")


def _set_keys(text: str, values: dict[str, str]) -> str:
    """Set ``key = value`` lines inside SECTION, adding the section or keys if missing."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if ln.strip() == SECTION), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(SECTION)
        lines.extend(f"{k} = {v}" for k, v in values.items())
        return "\n".join(lines) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if _HEADER.match(lines[i])), len(lines))
    todo = dict(values)
    for i in range(start + 1, end):
        m = re.match(r"^(\s*)([A-Za-z_]+)(\s*=\s*)([^#]*?)(\s*#.*)?$", lines[i])
        if m and m.group(2) in todo:
            lines[i] = f"{m.group(1)}{m.group(2)}{m.group(3)}{todo.pop(m.group(2))}" + (
                f"  {m.group(5).strip()}" if m.group(5) else ""
            )
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    for k, v in todo.items():
        lines.insert(insert_at, f"{k} = {v}")
        insert_at += 1
    return "\n".join(lines) + "\n"


def _toml_str(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def switch(path: Path, on: bool, cap: float | None = None, provider: str | None = None) -> Lane:
    if cap is not None and not cap > 0:
        raise ValueError("cap must be a positive number of US dollars")
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    values = {"enabled": "true" if on else "false"}
    if provider is not None:
        values["provider"] = _toml_str(normalize(provider))
    if cap is not None:
        values["monthly_cap_usd"] = f"{cap:g}"
    elif on and lane_from_text(text).monthly_cap_usd <= 0:
        values["monthly_cap_usd"] = f"{DEFAULT_CAP_USD:g}"
    path.write_text(_set_keys(text, values), encoding="utf-8")
    return load_lane(path)


def describe(lane: Lane, spent: float) -> str:
    if not lane.enabled:
        return "付費備用通道：關（被所有訂閱模型拒答的合法要求不會改派到付費服務）"
    who = lane.provider or "（尚未設定服務，開了也不會派）"
    left = max(lane.monthly_cap_usd - spent, 0.0)
    state = "已達上限，本月停用" if spent >= lane.monthly_cap_usd else f"本月還剩 US${left:g}"
    return (
        f"付費備用通道：開｜服務 {who}｜月上限 US${lane.monthly_cap_usd:g}｜"
        f"本月已用 US${spent:g}｜{state}"
    )


def main(argv: list[str] | None = None) -> int:
    from ai_workbench.router.__main__ import lane_spent

    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.lane")
    p.add_argument("action", choices=["status", "on", "off"])
    p.add_argument("--config", required=True, help="router.toml")
    p.add_argument("--cap", type=float, help="monthly cap in US$ (default 5 when first turned on)")
    p.add_argument("--provider", help="the lane's provider name as OpenClaw knows it")
    p.add_argument("--spend", help="spend.csv (default: ledger/spend.csv next to the config)")
    p.add_argument("--tz", default="Asia/Taipei")
    args = p.parse_args(argv)
    path = Path(args.config)
    try:
        if args.action == "status":
            lane = load_lane(path) if path.exists() else Lane()
        else:
            lane = switch(path, args.action == "on", args.cap, args.provider)
    except (ValueError, OSError) as exc:
        print(f"沒辦法更改通道設定：{exc}", file=sys.stderr)
        return 1
    spend = Path(args.spend) if args.spend else path.parent.parent / "ledger" / "spend.csv"
    month = datetime.now(UTC).astimezone(ZoneInfo(args.tz)).strftime("%Y-%m")
    print(describe(lane, lane_spent(spend, month, lane.provider)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
