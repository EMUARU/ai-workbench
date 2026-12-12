"""Who used the quota: the owner directly, or the platform.

Three sources, from exact to estimated:

* **Paid APIs (exact).** Give the platform its own Anthropic workspace / OpenAI
  project (or key). ``import_costs`` reads the provider's cost report and files
  each line under ``scope = platform`` or ``personal`` by that id.
* **ChatGPT plan (exact, from OpenAI).** OpenClaw signs in with ChatGPT as its own
  app; ChatGPT Settings → Usage shows OpenClaw's share of the weekly plan. Record it
  as the ``app`` window; the owner's part is ``weekly − app``.
* **Other subscription quotas (estimate with bounds).** Providers report one total.
  The platform logs when it was using a provider (``platform-activity.jsonl``);
  every rise in the total between two readings is filed as the owner's when the
  platform was idle in between (certain) or as "platform, may include the owner"
  when it was not. More frequent readings around platform jobs tighten the bounds.
"""

from __future__ import annotations

import csv
import json
import math
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ai_workbench.router.dispatch import normalize
from ai_workbench.router.usage import SPEND_FIELDS, _parse_time, _rows

ACTIVITY_FILE = "platform-activity.jsonl"
AUTO_NOTE = "auto:"


# --- platform activity log -------------------------------------------------


@dataclass(frozen=True)
class Activity:
    provider: str
    start: datetime
    end: datetime
    task: str = ""


def log_activity(path: Path, provider: str, start: datetime, end: datetime, task: str = "") -> None:
    if end < start:
        raise ValueError("activity ends before it starts")
    row = {
        "provider": normalize(provider),
        "start": start.astimezone(UTC).isoformat(timespec="seconds"),
        "end": end.astimezone(UTC).isoformat(timespec="seconds"),
        "task": task,
    }
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def load_activity(path: Path) -> tuple[list[Activity], int]:
    """Activities, and how many lines could not be read (those make bounds unsafe)."""
    out: list[Activity] = []
    bad = 0
    if not path.exists():
        return out, bad
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            start, end = _parse_time(raw["start"]), _parse_time(raw["end"])
            if start is None or end is None or end < start:
                raise ValueError
            out.append(Activity(normalize(raw["provider"]), start, end, raw.get("task", "")))
        except (ValueError, KeyError, TypeError, AttributeError):
            bad += 1
    return out, bad


def sessions_activity(
    sessions_json: dict, previous: dict[str, int], since: datetime, now: datetime
) -> tuple[list[Activity], dict[str, int]]:
    """Turn two polls of ``openclaw sessions --all-agents --json`` into activity.

    A session whose token total grew since the last poll was busy in (since, now].
    Returns the activities and the new token snapshot to pass next time. Sessions
    whose provider can't be told are filed under ``unknown`` (never dropped).
    """
    acts: list[Activity] = []
    snapshot: dict[str, int] = {}
    for s in sessions_json.get("sessions") or []:
        key = str(s.get("key") or s.get("sessionKey") or s.get("sessionId") or "")
        tokens = s.get("totalTokens")
        if not key or not isinstance(tokens, int | float) or not math.isfinite(tokens):
            continue
        snapshot[key] = int(tokens)
        if not previous or int(tokens) <= previous.get(key, 0):
            continue  # first poll only sets the baseline
        acts.append(Activity(_session_provider(s), since, now, f"openclaw:{key}"))
    return acts, snapshot


def _session_provider(s: dict) -> str:
    for k in ("modelProvider", "provider", "providerOverride"):
        if isinstance(s.get(k), str) and s[k].strip():
            return _provider_from_openclaw(s[k])
    model = s.get("model") or s.get("modelOverride") or ""
    if isinstance(model, str) and "/" in model:
        return _provider_from_openclaw(model.split("/", 1)[0])
    if isinstance(model, str) and model.startswith("claude"):
        return "claude"
    if isinstance(model, str) and model.startswith(("gpt", "o3", "o4", "codex")):
        return "chatgpt"
    return "unknown"


def _provider_from_openclaw(name: str) -> str:
    name = name.strip().lower()
    table = {
        "anthropic": "claude",
        "claude-cli": "claude",
        "openai": "chatgpt",
        "openai-codex": "chatgpt",
        "codex": "chatgpt",
    }
    return table.get(name, normalize(name))


# --- subscription split ----------------------------------------------------


@dataclass
class Split:
    provider: str
    window: str
    total: float | None = None
    owner: float = 0.0  # certainly the owner's
    platform: float = 0.0  # platform was active: platform's, may include the owner's
    unknown: float = 0.0  # no reading to bracket it
    exact: bool = False
    notes: list[str] = field(default_factory=list)

    def line(self) -> str:
        if self.total is None:
            return "分不出來：帳本沒有這個窗口的讀數"
        if self.exact:
            return (
                f"共 {self.total:g}%：你自己 {self.owner:g}%、平台 {self.platform:g}%"
                "（OpenAI 官方的分 App 數字）"
            )
        parts = [f"共 {self.total:g}%：你自己至少 {self.owner:g}%"]
        parts.append(f"平台最多 {self.platform:g}%（那段時間平台在跑，可能含你同時用的）")
        if self.unknown:
            parts.append(f"{self.unknown:g}% 分不出（兩次讀數之間沒有資料）")
        return "，".join(parts) + "（估計）"


def _readings(rows: list[dict], provider: str, window: str) -> list[tuple[datetime, float]]:
    out = []
    for r in rows:
        if r.get("purpose", "daily") == "eval":
            continue
        if normalize(r.get("provider", "")) != provider or r.get("window") != window:
            continue
        t = _parse_time(r.get("date", ""))
        try:
            v = float(r.get("used_pct") or "")
        except ValueError:
            continue
        if t is not None and math.isfinite(v) and 0 <= v <= 100:
            out.append((t, v))
    return sorted(out)


def _busy(acts: list[Activity], provider: str, a: datetime, b: datetime) -> bool:
    return any(x.provider in (provider, "unknown") and x.start <= b and x.end >= a for x in acts)


def subscription_split(
    rows: list[dict], acts: list[Activity], provider: str, window: str, bad_activity: int = 0
) -> Split:
    """Split the current window's total between the owner and the platform."""
    provider = normalize(provider)
    sp = Split(provider, window)
    reads = _readings(rows, provider, window)
    if not reads:
        return sp
    # the current window starts after the last drop in the readings
    start = 0
    for i in range(1, len(reads)):
        if reads[i][1] < reads[i - 1][1]:
            start = i
    cur = reads[start:]
    sp.total = cur[-1][1]
    if provider == "chatgpt" and window == "weekly":
        app = [r for r in _readings(rows, provider, "app") if r[0] >= cur[0][0]]
        if app and app[-1][1] <= sp.total:
            sp.exact = True
            sp.platform = app[-1][1]
            sp.owner = round(sp.total - sp.platform, 4)
            return sp
    # before the first reading of this window
    first_t, first_v = cur[0]
    prev_t = reads[start - 1][0] if start > 0 else None
    if prev_t is None:
        sp.unknown += first_v
    elif _busy(acts, provider, prev_t, first_t):
        sp.platform += first_v
    else:
        sp.owner += first_v
    for (a_t, a_v), (b_t, b_v) in zip(cur, cur[1:], strict=False):
        d = b_v - a_v
        if _busy(acts, provider, a_t, b_t):
            sp.platform += d
        else:
            sp.owner += d
    if bad_activity:
        # an unreadable activity line might hide platform use: nothing is certainly the owner's
        sp.notes.append(f"活動紀錄有 {bad_activity} 行讀不懂，已把「你自己」改算成分不出")
        sp.unknown += sp.owner
        sp.owner = 0.0
    sp.owner, sp.platform, sp.unknown = (round(x, 4) for x in (sp.owner, sp.platform, sp.unknown))
    return sp


# --- paid API cost reports -------------------------------------------------


def import_costs(report: dict, vendor: str, platform_ids: set[str]) -> dict[tuple[str, str], float]:
    """Total USD per (month, scope) from one provider cost report.

    ``vendor`` is ``anthropic`` (``GET /v1/organizations/cost_report`` grouped by
    ``workspace_id``; amounts are cents as decimal strings) or ``openai``
    (``GET /v1/organization/costs`` grouped by ``project_id`` or ``api_key_id``;
    ``amount.value`` in dollars). Lines whose id is in ``platform_ids`` are the
    platform's; everything else, including the default workspace, is personal.
    Raises ValueError on anything it does not recognise rather than guess.
    """
    totals: dict[tuple[str, str], float] = {}
    for bucket in report.get("data") or []:
        if vendor == "anthropic":
            month = str(bucket["starting_at"])[:7]
        elif vendor == "openai":
            month = datetime.fromtimestamp(int(bucket["start_time"]), UTC).strftime("%Y-%m")
        else:
            raise ValueError(f"unknown vendor {vendor!r}")
        for r in bucket.get("results") or []:
            if vendor == "anthropic":
                if (r.get("currency") or "USD").upper() != "USD":
                    raise ValueError(f"unexpected currency {r.get('currency')!r}")
                usd = float(r["amount"]) / 100
                ids = {r.get("workspace_id")}
            else:
                amt = r["amount"]
                if (amt.get("currency") or "usd").lower() != "usd":
                    raise ValueError(f"unexpected currency {amt.get('currency')!r}")
                usd = float(amt["value"])
                ids = {r.get("project_id"), r.get("api_key_id")}
            if not math.isfinite(usd):
                raise ValueError("cost amount is not a finite number")
            scope = "platform" if ids & platform_ids else "personal"
            totals[(month, scope)] = totals.get((month, scope), 0.0) + usd
    return totals


def write_costs(spend_path: Path, totals: dict[tuple[str, str], float], vendor: str) -> int:
    """Replace this vendor's imported rows for the months in ``totals``; keep the rest."""
    item = f"{vendor} API"
    months = {m for m, _ in totals}
    rows = [
        r
        for r in _rows(spend_path)
        if not (
            r.get("item") == item
            and r.get("month") in months
            and (r.get("note") or "").startswith(AUTO_NOTE)
        )
    ]
    for (month, scope), usd in sorted(totals.items()):
        rows.append(
            {
                "month": month,
                "item": item,
                "kind": "api",
                "amount_usd": f"{usd:.2f}",
                "note": f"{AUTO_NOTE}{vendor} 官方帳單，依 workspace/project 分",
                "scope": scope,
            }
        )
    tmp = spend_path.with_suffix(spend_path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=SPEND_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, spend_path)
    return len(totals)


# --- command line ----------------------------------------------------------


def split_lines(
    quota_path: Path, providers: tuple[str, ...] = ("chatgpt", "claude", "muse")
) -> list[str]:
    """One line per provider's weekly window for the usage report."""
    act_path = quota_path.with_name(ACTIVITY_FILE)
    rows = _rows(quota_path)
    acts, bad = load_activity(act_path)
    out = []
    for provider in providers:
        sp = subscription_split(rows, acts, provider, "weekly", bad)
        if sp.total is None:
            continue
        if not sp.exact and not act_path.exists():
            out.append(f"{provider} 每週：平台活動還沒開始記錄，分不出你和平台各用多少")
            continue
        out.append(f"{provider} 每週：{sp.line()}")
        out += [f"  {n}" for n in sp.notes]
    return out


def main(argv: list[str] | None = None) -> int:
    import argparse
    import subprocess
    import sys

    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.attribution")
    p.add_argument("--ledger", default="ledger/quota-daily.csv")
    sub = p.add_subparsers(dest="cmd", required=True)
    s_split = sub.add_parser("split", help="show the owner / platform split per provider")
    s_split.add_argument("--provider", action="append")
    s_run = sub.add_parser(
        "run", help="run a platform job (after --) and log it as platform activity"
    )
    s_run.add_argument("provider")
    s_run.add_argument("--task", default="")
    s_log = sub.add_parser("log", help="log a finished platform job")
    s_log.add_argument("provider")
    s_log.add_argument("--start", required=True)
    s_log.add_argument("--end", required=True)
    s_log.add_argument("--task", default="")
    s_poll = sub.add_parser("poll", help="log OpenClaw sessions that used tokens since last poll")
    s_poll.add_argument("sessions_json", help="output of openclaw sessions --all-agents --json")
    s_poll.add_argument("--state", default="secretary-state/sessions-tokens.json")
    s_cost = sub.add_parser("import-costs", help="file an API cost report under platform/personal")
    s_cost.add_argument("report_json")
    s_cost.add_argument("--vendor", choices=["anthropic", "openai"], required=True)
    s_cost.add_argument("--platform-id", action="append", default=[], required=True)
    s_cost.add_argument("--spend", help="spend.csv (default: next to the ledger)")
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1 :]
    args = p.parse_args(argv)
    ledger = Path(args.ledger)
    act_path = ledger.with_name(ACTIVITY_FILE)
    now = datetime.now(UTC)

    if args.cmd == "split":
        provs = tuple(normalize(x) for x in args.provider) if args.provider else None
        lines = split_lines(ledger, provs) if provs else split_lines(ledger)
        print("\n".join(lines) if lines else "帳本沒有每週讀數，分不出來")
        return 0
    if args.cmd == "run":
        cmd = command
        if not cmd:
            p.error("run needs a command after --")
        start = datetime.now(UTC)
        try:
            rc = subprocess.call(cmd)  # noqa: S603 - the owner's own platform job
        finally:
            log_activity(act_path, args.provider, start, datetime.now(UTC), args.task)
        return rc
    if args.cmd == "log":
        start, end = _parse_time(args.start), _parse_time(args.end)
        if start is None or end is None:
            p.error("--start/--end must be ISO times")
        log_activity(act_path, args.provider, start, end, args.task)
        return 0
    if args.cmd == "poll":
        state = Path(args.state)
        prev: dict = {}
        since = now
        if state.exists():
            saved = json.loads(state.read_text(encoding="utf-8"))
            prev = saved.get("tokens", {})
            since = _parse_time(saved.get("at", "")) or now
        text = (
            sys.stdin.read()
            if args.sessions_json == "-"
            else Path(args.sessions_json).read_text(encoding="utf-8")
        )
        acts, snap = sessions_activity(json.loads(text), prev, since, now)
        for a in acts:
            log_activity(act_path, a.provider, a.start, a.end, a.task)
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(
            json.dumps({"at": now.isoformat(timespec="seconds"), "tokens": snap}), encoding="utf-8"
        )
        print(f"記下 {len(acts)} 段平台活動")
        return 0
    # import-costs
    report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    totals = import_costs(report, args.vendor, set(args.platform_id))
    spend = Path(args.spend) if args.spend else ledger.with_name("spend.csv")
    write_costs(spend, totals, args.vendor)
    for (month, scope), usd in sorted(totals.items()):
        who = "平台" if scope == "platform" else "你自己"
        print(f"{month} {args.vendor} API {who}：US${usd:,.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
