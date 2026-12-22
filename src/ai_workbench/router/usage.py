"""Whole-service usage and spend, in plain language.

Answers "整個服務用了多少" from two private ledgers:

- ``quota-daily.csv``: quota readings per provider and window (5h, weekly).
  the secretary's background refresh appends live ones (``record_readings``); others come
  from screenshots or the Claude app's usage card, typed in with ``record_quota``.
- ``spend.csv``: money per month. Subscriptions and refunds add up; a
  ``credits_used`` row is a month-to-date reading, so only the latest one counts.

Nothing is guessed: a provider with no reading is listed under "不知道" with the reason.
"""

from __future__ import annotations

import csv
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.filelock import locked

QUOTA_FIELDS = [
    "date",
    "provider",
    "window",
    "purpose",
    "used_pct",
    "reset_at",
    "source",
    "manual_minutes",
    "note",
    "refresh",  # which automatic refresh wrote the row; empty: typed in, or an older version
]
SPEND_FIELDS = [
    "month",
    "item",
    "kind",
    "amount_usd",
    "charged_on",
    "renewal_date",
    "note",
    "scope",  # platform (default, counts toward the budget) | personal (shown, not counted)
]

# Default report names and order; the secretary passes its own from ``ai_workbench.vendors``.
PROVIDERS = {
    "chatgpt": "ChatGPT Plus（OpenClaw 主力）",
    "claude": "Claude Pro",
    "muse": "Muse",
    "local": "本機模型",
}
WINDOW_NAMES = {
    "5h": "5 小時",
    "daily": "每天",
    "weekly": "每週",
    "monthly": "每月",
    "app": "OpenClaw 分配上限",
}
OPENCLAW_PROVIDER = {"openai": "chatgpt", "anthropic": "claude", "meta": "muse"}
OPENCLAW_WINDOW = {"5h": "5h", "week": "weekly", "weekly": "weekly"}
STALE_HOURS = 1.0  # owner rule (2026-12-13): an older reading is expired, not "current"

# Providers that OpenClaw is expected to report live. A provider listed here but
# missing from ``openclaw status --usage --json`` is named, never skipped silently.
LIVE_PROVIDERS = ("chatgpt", "claude")
# Why a provider can be missing. OpenClaw 2026.12.8 leaves Anthropic out, with no error,
# when it has no credential that may read usage: a setup-token alone (inference-only,
# no ``user:profile`` scope), no claude.ai web session key, and no logged-in
# ``claude-cli`` backend. Verified with a clean install; see docs/usage.md.
MISSING_REASON = {
    "claude": (
        "OpenClaw 沒回報 Claude 額度：沒有能讀用量的登入"
        "（例如只有 setup-token，或 Claude Code 登入已過期），見 docs/usage.md"
    ),
}
# Providers whose readings are typed in by hand when OpenClaw cannot read them.
MANUAL_SOURCE = {"claude": "claude.ai 設定 → 用量"}
ERROR_MAX_CHARS = 160
_SECONDS = re.compile(r"T\d\d:\d\d:\d\d")


def typed_in(row: dict) -> bool:
    """Somebody typed this reading in, so it says nothing about automatic reading.

    Automatic rows carry their refresh. Rows from before that column are told apart by what
    only the automatic writers did: a failure, OpenClaw's plan note, or a time with seconds.
    """
    if row.get("refresh"):
        return False
    try:
        float(row.get("used_pct") or "")
    except ValueError:
        return False  # "unverified": only a failed automatic reading writes it
    if row.get("source") == "openclaw":
        return not (row.get("note") or "").startswith("plan=")
    return row.get("source") == "manual" or not _SECONDS.search(row.get("date", ""))


@dataclass(frozen=True)
class Budget:
    normal_usd: float = 60.0
    max_usd: float = 100.0
    notice_usd: float = 0.0  # tell the owner once the month passes this (0 = off)
    # Fixed monthly fees assumed until the real charge is recorded, {"Plan": usd}
    monthly_fixed: dict[str, float] = field(default_factory=dict)


# --- reading and writing ----------------------------------------------------


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    """Add rows. One writer at a time: another one's rows must survive a new column."""
    with locked(path):
        new = not path.exists() or path.stat().st_size == 0
        if not new:
            with path.open(encoding="utf-8-sig", newline="") as fh:
                header = next(csv.reader(fh), [])
            if header != fields:  # a column was added: rewrite once with the new header
                _rewrite(path, fields)
        with path.open("a", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            if new:
                w.writeheader()
            w.writerows(rows)


def _rewrite(path: Path, fields: list[str]) -> None:
    """All or nothing: a crash must not cost the ledger."""
    old = _rows(path)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            w.writerows(old)
        for attempt in range(5):  # Windows refuses the swap while someone reads the file
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        tmp.unlink(missing_ok=True)


def _parse_time(text: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(text.strip())
    except (ValueError, AttributeError):
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def record_quota(
    path: Path,
    now: datetime,
    provider: str,
    window: str,
    used_pct: float,
    reset_at: str = "",
    source: str = "manual",
    note: str = "",
) -> dict:
    if not 0 <= used_pct <= 100:
        raise ValueError(f"used_pct must be within 0-100, got {used_pct}")
    row = {
        "date": now.isoformat(timespec="minutes"),
        "provider": provider,
        "window": window,
        "purpose": "daily",
        "used_pct": f"{used_pct:g}",
        "reset_at": reset_at,
        "source": source,
        "note": note,
    }
    _append(path, QUOTA_FIELDS, [row])
    return row


def record_spend(
    path: Path,
    month: str,
    item: str,
    kind: str,
    amount_usd: str,
    charged_on: str = "",
    note: str = "",
    scope: str = "platform",
) -> dict:
    if scope not in ("platform", "personal"):
        raise ValueError(f"scope must be platform or personal, got {scope}")
    row = {
        "month": month,
        "item": item,
        "kind": kind,
        "amount_usd": amount_usd,
        "charged_on": charged_on,
        "note": note,
        "scope": scope,
    }
    _append(path, SPEND_FIELDS, [row])
    return row


def openclaw_readings(
    data: dict, now: datetime, providers: dict[str, str] | None = None
) -> list[dict]:
    """Turn ``openclaw status --usage --json`` into ledger rows.

    ``providers`` maps OpenClaw's provider ids to ours; others are left out.
    """
    providers = OPENCLAW_PROVIDER if providers is None else providers
    rows = []
    for prov in (data.get("usage") or {}).get("providers") or []:
        provider = providers.get(str(prov.get("provider", "")).lower())
        if not provider:
            continue
        for win in prov.get("windows") or []:
            window = OPENCLAW_WINDOW.get(str(win.get("label", "")).lower())
            pct = win.get("usedPercent")
            if window is None or not isinstance(pct, int | float):
                continue
            reset = win.get("resetAt")
            reset_at = (
                datetime.fromtimestamp(reset / 1000, UTC).isoformat(timespec="minutes")
                if isinstance(reset, int | float)
                else ""
            )
            rows.append(
                {
                    "date": now.isoformat(timespec="minutes"),
                    "provider": provider,
                    "window": window,
                    "purpose": "daily",
                    "used_pct": f"{pct:g}",
                    "reset_at": reset_at,
                    "source": "openclaw",
                    "note": f"plan={prov.get('plan', '')}",
                }
            )
    return rows


def parse_openclaw(text: str) -> dict:
    """Parse ``openclaw status --usage --json`` output.

    OpenClaw may print log lines before and after the JSON (some contain braces), so
    try each ``{`` that starts a line and decode one object from there.
    Raises ``ValueError`` when no JSON object is found.
    """
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{" and (i == 0 or text[i - 1] == "\n"):
            try:
                data, _ = decoder.raw_decode(text, i)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data
    raise ValueError("no JSON object in OpenClaw output")


def _one_line(text: str) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= ERROR_MAX_CHARS else flat[: ERROR_MAX_CHARS - 1] + "…"


def openclaw_gaps(
    data: dict,
    expected: tuple[str, ...] = LIVE_PROVIDERS,
    providers: dict[str, str] | None = None,
) -> dict[str, str]:
    """Providers OpenClaw did not give a reading for, with the reason in plain words."""
    providers = OPENCLAW_PROVIDER if providers is None else providers
    seen: dict[str, str] = {}
    for prov in (data.get("usage") or {}).get("providers") or []:
        provider = providers.get(str(prov.get("provider", "")).lower())
        if not provider:
            continue
        # Count only windows that become ledger rows (same test as openclaw_readings).
        has_window = any(
            OPENCLAW_WINDOW.get(str(w.get("label", "")).lower()) is not None
            and isinstance(w.get("usedPercent"), int | float)
            for w in prov.get("windows") or []
        )
        if has_window:
            seen[provider] = ""
        elif provider not in seen:
            seen[provider] = _one_line(prov.get("error") or "沒有 5 小時或每週的額度視窗")
    gaps = {}
    for provider in expected:
        if provider not in seen:
            gaps[provider] = MISSING_REASON.get(provider, "OpenClaw 沒回報這家的額度")
        elif seen[provider]:
            gaps[provider] = f"OpenClaw 讀取出錯：{seen[provider]}"
    return gaps


def record_readings(path: Path, rows: list[dict], refresh: str = "") -> None:
    _append(path, QUOTA_FIELDS, [{**row, "refresh": refresh} for row in rows])


def ensure_monthly_fixed(path: Path, month: str, fixed: dict[str, float]) -> None:
    """Idempotent defaults; actual statement reconciliation replaces these rows."""
    rows = _rows(path)
    for product, usd in fixed.items():
        if not any(
            x.get("month") == month
            and x.get("kind") == "subscription"
            and x.get("item", "").startswith(product)
            for x in rows
        ):
            record_spend(
                path,
                month,
                product + " 月費（待核對）",
                "subscription",
                usd,
                note="待核對：無信用卡含稅實扣",
                scope="platform",
            )


def failed_reading(
    path: Path,
    provider: str,
    now: datetime,
    reason: str,
    windows: tuple[str, ...] = ("5h", "weekly"),
    refresh: str = "",
) -> None:
    _append(
        path,
        QUOTA_FIELDS,
        [
            dict(
                date=now.isoformat(),
                provider=provider,
                window=w,
                purpose="daily",
                used_pct="unverified",
                source=reason,
                refresh=refresh,
            )
            for w in windows
        ],
    )


# --- report -----------------------------------------------------------------


def _local(t: datetime, tz: ZoneInfo) -> str:
    return t.astimezone(tz).strftime("%m/%d %H:%M")


def _ago(t: datetime, now: datetime) -> str:
    mins = int((now - t).total_seconds() // 60)
    if mins < 60:
        return f"{max(mins, 0)} 分鐘前"
    if mins < 48 * 60:
        return f"{mins // 60} 小時前"
    return f"{mins // 1440} 天前"


def quota_lines(
    rows: list[dict], now: datetime, tz: ZoneInfo, names: dict[str, str] | None = None
) -> tuple[dict, list[str]]:
    """Latest reading per (provider, window). Returns {provider: [lines]} and unknowns."""
    names = names or PROVIDERS
    latest: dict[tuple[str, str], tuple[datetime, dict]] = {}
    for row in rows:
        t = _parse_time(row.get("date", ""))
        if t is None or row.get("purpose", "daily") == "eval":
            continue
        key = (row.get("provider", "").lower(), row.get("window", ""))
        if key not in latest or t >= latest[key][0]:
            latest[key] = (t, row)
    out: dict[str, list[str]] = {}
    unknown: list[str] = []
    for (provider, window), (t, row) in sorted(latest.items()):
        name = WINDOW_NAMES.get(window, window)
        cell = (row.get("used_pct") or "").strip()
        reset = _parse_time(row.get("reset_at", ""))
        src = row.get("source") or "未記來源"
        if reset is not None and reset <= now:
            out.setdefault(provider, []).append(
                f"{name}：上次讀數 {cell}% 後已在 {_local(reset, tz)} 重置，現在用量不明"
            )
            continue
        if not cell or cell == "unverified":
            unknown.append(f"{names.get(provider, provider)} {name}：查不到讀數（{src}）")
            continue
        if now - t > timedelta(hours=STALE_HOURS):
            line = f"{name}：過期（讀取 {_local(t, tz)}）；不得分派，現在用量不明；來源 {src}"
            if provider in MANUAL_SOURCE:
                line += (
                    f"（到 {MANUAL_SOURCE[provider]} 看，再用 `secretary usage quota {provider} "
                    f"{window} <百分比> --reset <重置時間>` 記）"
                )
            out.setdefault(provider, []).append(line)
            continue
        used = float(cell)
        line = f"{name}：已用 {used:g}%，剩 {100 - used:g}%"
        if reset is not None:
            line += f"，{_local(reset, tz)} 重置"
        line += f"（{src}，讀取 {_local(t, tz)}，{_ago(t, now)}）"
        out.setdefault(provider, []).append(line)
    return out, unknown


def _usd(amount: float) -> str:
    return f"-US${-amount:,.2f}" if amount < 0 else f"US${amount:,.2f}"


def spend_summary(
    rows: list[dict], month: str, scope: str = "platform"
) -> tuple[float, list[str], list[str]]:
    """Total USD this month for one scope, the lines behind it, and unknown amounts.

    ``platform`` is what the workbench spends (counts toward the budget);
    ``personal`` is the owner's own use, shown but never counted.
    """
    total = 0.0
    lines: list[str] = []
    unknown: list[str] = []
    credits: dict[str, dict] = {}
    for row in rows:
        if row.get("month") != month or (row.get("scope") or "platform") != scope:
            continue
        kind = row.get("kind", "")
        if kind == "credits_used":
            credits[row.get("item", "")] = row  # month-to-date reading: last one wins
            continue
        cell = (row.get("amount_usd") or "").strip()
        if not cell or cell == "unverified":
            unknown.append(f"{row.get('item')}：金額未記帳")
            continue
        amount = float(cell)
        total += amount
        lines.append(f"{row.get('item')}：{_usd(amount)}")
    for item, row in credits.items():
        cell = (row.get("amount_usd") or "").strip()
        if not cell or cell == "unverified":
            unknown.append(f"{item}：查不到")
            continue
        amount = float(cell)
        total += amount
        lines.append(f"{item}：{_usd(amount)}（截至 {row.get('charged_on') or '未記日期'}）")
    return total, lines, unknown


def report(
    quota_path: Path,
    spend_path: Path,
    now: datetime,
    tz: ZoneInfo,
    budget: Budget | None = None,
    names: dict[str, str] | None = None,
    hidden: frozenset[str] = frozenset(),
) -> str:
    """``names``: the providers to list, in order. ``hidden``: turned-off ones, whose old
    readings stay in the ledger but are not shown."""
    budget = budget or Budget()
    names = names or PROVIDERS
    local_now = now.astimezone(tz)
    month = local_now.strftime("%Y-%m")
    quota_rows = [r for r in _rows(quota_path) if r.get("provider", "").lower() not in hidden]
    seen = {r.get("provider", "").lower() for r in quota_rows}
    per_provider, unknown = quota_lines(quota_rows, now, tz, names)
    ensure_monthly_fixed(spend_path, month, budget.monthly_fixed)
    spend_rows = _rows(spend_path)
    total, spend_lines, spend_unknown = spend_summary(spend_rows, month)
    own_total, own_lines, own_unknown = spend_summary(spend_rows, month, "personal")
    spend_unknown += own_unknown

    out = [f"整個服務用量（{local_now:%m/%d %H:%M}）", ""]
    out.append(
        f"本月平台花費：已知 US${total:,.2f}；常態預算 US${budget.normal_usd:g}"
        f"（還有 {_usd(budget.normal_usd - total)}），上限 US${budget.max_usd:g}"
    )
    fixed, _, _ = spend_summary(
        [r for r in spend_rows if r.get("kind") in ("subscription", "refund")], month
    )
    out.append(
        f"固定支出 US${fixed:.2f}＋變動支出 US${total - fixed:.2f}"
        f"＝本月已記帳合計 US${total:.2f}；剩餘 US${budget.normal_usd - total:.2f}"
    )
    out.append("Claude API 平台：未知，待 openclaw Workspace 成本紀錄；未驗證不得呼叫")
    out.append("Claude API 個人：未知，待其他 Workspace 紀錄；分不清的歷史費用待拆分，不是零費用")
    if budget.notice_usd and total > budget.notice_usd:
        out.append(f"警告：合計超過 US${budget.notice_usd:g}，主動通知使用者")
    if total >= budget.max_usd:
        out.append("⚠ 已到上限：不要再開額外用量或買點數")
    elif total >= budget.normal_usd:
        out.append("⚠ 已超過常態預算：自動加碼應停止")
    out += [f"・{line}" for line in spend_lines]
    if own_lines:
        out.append(f"你個人的用量（只顯示，不算進上面的總額）：US${own_total:,.2f}")
        out += [f"・{line}" for line in own_lines]
    out.append("")
    out.append("各家額度：")
    for provider, name in names.items():
        lines = per_provider.pop(provider, [])
        if lines:
            out.append(f"{name}")
            out += [f"・{line}" for line in lines]
        elif provider == "local":
            out.append(f"{name}：不計額度、不花錢（只看電腦負載）")
        elif provider not in seen:
            unknown.append(f"{name}：帳本沒有讀數")
    for provider, lines in per_provider.items():
        out.append(provider)
        out += [f"・{line}" for line in lines]
    from ai_workbench.router.attribution import split_lines  # noqa: PLC0415 - avoids a cycle

    who = split_lines(quota_path, now, tuple(p for p in names if p != "local"))
    if who:
        out += ["", "誰用的（你自己直接用 vs 平台）："]
        out += [f"・{line}" for line in who]
    gaps = unknown + spend_unknown
    if gaps:
        out += ["", "不知道的部分："]
        out += [f"・{g}" for g in gaps]
    out += ["", "各家百分比不能相加：每家的上限單位不同。"]
    return "\n".join(out)
