"""Owner's switch for the paid low-restriction lane.

python -m ai_workbench.router.lane status --config router.toml
python -m ai_workbench.router.lane on  --config router.toml [--cap 5] [--provider NAME]
python -m ai_workbench.router.lane off --config router.toml

The lane is off by default. When on, the router uses it only after every
subscription model refused a legal request, and stops once this month's
platform ``kind = lane`` rows in spend.csv reach the cap (``router.__main__.lane_spent``).

The file is edited in place so comments and other sections stay as they are. The
new text is parsed and checked before it replaces the file (atomically); if the
section is written in a form this editor does not handle, nothing is changed.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import sys
import tempfile
import tomllib
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.router.dispatch import (
    SUBSCRIPTION_PROVIDERS,
    Lane,
    lane_from_text,
    load_lane,
    normalize,
)

SECTION = "[lanes.low_restriction]"
DEFAULT_CAP_USD = 5.0
_SECTION_RE = re.compile(r'^\s*\[\s*"?lanes"?\s*\.\s*"?low_restriction"?\s*\]\s*(#.*)?$')
_HEADER_RE = re.compile(r"^\s*\[")
_KEY_RE = re.compile(r"^(\s*)([A-Za-z_]+)(\s*=\s*)(.*)$")
_PROVIDER_RE = re.compile(r"^[a-z0-9][a-z0-9._:/-]*$")


def _split_comment(rest: str) -> tuple[str, str]:
    """Split ``value  # comment`` at the first ``#`` outside a quoted string."""
    quote, escaped = "", False
    for i, ch in enumerate(rest):
        if quote:
            if escaped:
                escaped = False
            elif ch == "\\" and quote == '"':
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "#":
            return rest[:i].rstrip(), rest[i:]
    return rest.rstrip(), ""


def _set_keys(text: str, values: dict[str, str]) -> str:
    """Set ``key = value`` lines inside the lane section, adding it or keys if missing."""
    lines = text.splitlines()
    start = next((i for i, ln in enumerate(lines) if _SECTION_RE.match(ln)), None)
    if start is None:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(SECTION)
        lines.extend(f"{k} = {v}" for k, v in values.items())
        return "\n".join(lines) + "\n"
    end = next((i for i in range(start + 1, len(lines)) if _HEADER_RE.match(lines[i])), len(lines))
    todo = dict(values)
    for i in range(start + 1, end):
        m = _KEY_RE.match(lines[i])
        if m and m.group(2) in todo:
            _, comment = _split_comment(m.group(4))
            new = f"{m.group(1)}{m.group(2)}{m.group(3)}{todo.pop(m.group(2))}"
            lines[i] = f"{new}  {comment}" if comment else new
    insert_at = end
    while insert_at > start + 1 and not lines[insert_at - 1].strip():
        insert_at -= 1
    for k, v in todo.items():
        lines.insert(insert_at, f"{k} = {v}")
        insert_at += 1
    return "\n".join(lines) + "\n"


def _check_provider(provider: str) -> str:
    name = normalize(provider)
    if not _PROVIDER_RE.match(name):
        raise ValueError(f"provider name {provider!r} must be letters, digits, . _ : / -")
    if name in SUBSCRIPTION_PROVIDERS:
        raise ValueError(f"{name} is a subscription model, not a paid lane")
    return name


def switch(path: Path, on: bool, cap: float | None = None, provider: str | None = None) -> Lane:
    if cap is not None and not (math.isfinite(cap) and cap > 0):
        raise ValueError("cap must be a positive, finite number of US dollars")
    raw = path.read_bytes() if path.exists() else b""
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    tomllib.loads(text)  # refuse to touch a file that is already broken
    values = {"enabled": "true" if on else "false"}
    if provider is not None:
        values["provider"] = f'"{_check_provider(provider)}"'
    if cap is not None:
        values["monthly_cap_usd"] = repr(float(cap))
    elif on and lane_from_text(text).monthly_cap_usd <= 0:
        values["monthly_cap_usd"] = repr(DEFAULT_CAP_USD)
    new = _set_keys(text, values)
    try:
        got = lane_from_text(new)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"the lane section has a layout this tool can't edit: {exc}") from exc
    want_cap = float(cap) if cap is not None else None
    if (
        got.enabled is not on
        or (provider is not None and got.provider != normalize(provider))
        or (want_cap is not None and got.monthly_cap_usd != want_cap)
    ):
        raise ValueError("the lane section has a layout this tool can't edit; edit it by hand")
    data = ("﻿" if bom else "") + new
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return got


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


def default_spend(config: Path) -> Path:
    """Data-repo layout: <repo>/config/router.toml and <repo>/ledger/spend.csv."""
    return config.resolve().parent.parent / "ledger" / "spend.csv"


def main(argv: list[str] | None = None) -> int:
    from ai_workbench.router.__main__ import lane_spent

    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.lane")
    p.add_argument("action", choices=["status", "on", "off"])
    p.add_argument("--config", required=True, help="router.toml")
    p.add_argument("--cap", type=float, help="monthly cap in US$ (default 5 when first turned on)")
    p.add_argument("--provider", help="the lane's provider name as OpenClaw knows it")
    p.add_argument("--spend", help="spend.csv (default: <repo>/ledger/spend.csv)")
    p.add_argument("--tz", default="Asia/Taipei")
    args = p.parse_args(argv)
    path = Path(args.config)
    try:
        if args.action == "status":
            lane = load_lane(path) if path.exists() else Lane()
        else:
            lane = switch(path, args.action == "on", args.cap, args.provider)
    except (ValueError, OSError, tomllib.TOMLDecodeError) as exc:
        verb = "讀不到" if args.action == "status" else "沒辦法更改"
        print(f"{verb}通道設定（{path}）：{exc}", file=sys.stderr)
        return 1
    spend = Path(args.spend) if args.spend else default_spend(path)
    month = datetime.now(UTC).astimezone(ZoneInfo(args.tz)).strftime("%Y-%m")
    print(describe(lane, lane_spent(spend, month, lane.provider)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
