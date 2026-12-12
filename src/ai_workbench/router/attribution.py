"""Who used the quota: the owner directly, or the platform.

Three sources, from exact to estimated:

* **Paid APIs (exact).** Give the platform its own Anthropic workspace / OpenAI
  project (or key). ``import_costs`` reads the provider's cost report and files
  each line under ``scope = platform`` or ``personal`` by that id.
* **ChatGPT plan (exact, from OpenAI).** OpenClaw signs in with ChatGPT as its own
  app; ChatGPT Settings → Usage shows OpenClaw's share of the weekly plan. Record it
  as the ``app`` window next to a fresh weekly reading; the owner's part is
  ``weekly − app``.
* **Other subscription quotas (estimate with bounds).** Providers report one total.
  The platform logs *when it was watching* (``coverage``) and *when it was using a
  provider* (``activity``) in ``platform-activity.jsonl``. A rise between two
  readings is certainly the owner's only if that whole stretch was watched and the
  platform was idle; it is "platform, may include the owner" when the platform was
  active; anything else is unknown. So "owner at least" is a lower bound and
  "platform at most" an upper bound.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.router.dispatch import normalize
from ai_workbench.router.usage import SPEND_FIELDS, _parse_time, _rows

ACTIVITY_FILE = "platform-activity.jsonl"
AUTO_NOTE = "auto:"
KNOWN_PROVIDERS = ("chatgpt", "claude", "muse")
UNKNOWN = "unknown"  # activity whose provider can't be told: counts for every provider
# Readings this close together are one observation (different sources round differently).
SAME_READING = timedelta(minutes=5)
# A drop smaller than this (in points) is noise between sources, not a reset.
RESET_DROP = 10.0
# Activity is widened by these margins: readings are stamped to the minute and a
# provider may report usage a little late.
PAD_BEFORE = timedelta(minutes=2)
PAD_AFTER = timedelta(minutes=15)
# The ChatGPT app reading must be this close to the weekly reading to be paired.
APP_PAIR = timedelta(minutes=30)


def provider_name(name: str) -> str:
    """Our provider id for an OpenClaw / CLI provider string; ``unknown`` if unsure."""
    raw = (name or "").strip().lower()
    table = {
        "anthropic": "claude",
        "claude-cli": "claude",
        "openai": "chatgpt",
        "openai-codex": "chatgpt",
        "codex": "chatgpt",
    }
    got = table.get(raw, normalize(raw))
    return got if got in KNOWN_PROVIDERS else UNKNOWN


# --- platform activity log -------------------------------------------------


@dataclass(frozen=True)
class Activity:
    provider: str
    start: datetime
    end: datetime
    task: str = ""


@dataclass
class Log:
    activity: list[Activity] = field(default_factory=list)
    coverage: list[tuple[datetime, datetime]] = field(default_factory=list)
    bad_lines: int = 0


def _stamp(t: datetime, up: bool = False) -> str:
    t = t.astimezone(UTC)
    if up and t.microsecond:
        t = t.replace(microsecond=0) + timedelta(seconds=1)
    return t.isoformat(timespec="seconds")


def _write(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def log_activity(path: Path, provider: str, start: datetime, end: datetime, task: str = "") -> None:
    if end < start:
        raise ValueError("activity ends before it starts")
    row = {
        "kind": "activity",
        "provider": provider_name(provider),
        "start": _stamp(start),
        "end": _stamp(end, up=True),
        "task": task,
    }
    _write(path, row)


def log_coverage(path: Path, start: datetime, end: datetime) -> None:
    """The platform's own use in [start, end] is fully recorded by activity lines."""
    if end < start:
        raise ValueError("coverage ends before it starts")
    _write(path, {"kind": "coverage", "start": _stamp(start), "end": _stamp(end, up=True)})


def load_log(path: Path) -> Log:
    log = Log()
    if not path.exists():
        return log
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
            start, end = _parse_time(raw["start"]), _parse_time(raw["end"])
            if start is None or end is None or end < start:
                raise ValueError
            if raw.get("kind", "activity") == "coverage":
                log.coverage.append((start, end))
            else:
                prov = provider_name(raw["provider"])
                log.activity.append(Activity(prov, start, end, raw.get("task", "")))
        except (ValueError, KeyError, TypeError, AttributeError):
            log.bad_lines += 1
    return log


def sessions_activity(
    sessions_json: dict, previous: dict | None, since: datetime, now: datetime
) -> tuple[list[Activity], dict[str, list]]:
    """Turn two polls of ``openclaw sessions --all-agents --json`` into activity.

    ``previous`` is the snapshot the last poll returned, or None on the first poll
    (which only sets the baseline). A session whose token count changed in any
    direction (used, compacted, reset), that is new, or that disappeared was busy
    in (since, now]. Returns the activities and the snapshot for next time.
    """
    acts: list[Activity] = []
    snapshot: dict[str, list] = {}
    for s in sessions_json.get("sessions") or []:
        if not isinstance(s, dict):
            continue
        key = str(s.get("key") or s.get("sessionKey") or s.get("sessionId") or "")
        tokens = s.get("totalTokens")
        if (
            not key
            or isinstance(tokens, bool)
            or not isinstance(tokens, int | float)
            or not math.isfinite(tokens)
        ):
            continue
        snapshot[key] = [int(tokens), _session_provider(s)]
    if previous is None:
        return acts, snapshot
    for key, (tokens, prov) in snapshot.items():
        old = previous.get(key)
        old_tokens = old[0] if isinstance(old, list) else old
        if old_tokens is None or old_tokens != tokens:
            acts.append(Activity(prov, since, now, f"openclaw:{key}"))
    for key, old in previous.items():
        if key not in snapshot:
            prov = old[1] if isinstance(old, list) and len(old) > 1 else UNKNOWN
            acts.append(Activity(provider_name(prov), since, now, f"openclaw:{key} (gone)"))
    return acts, snapshot


def _session_provider(s: dict) -> str:
    for k in ("modelProvider", "provider", "providerOverride"):
        if isinstance(s.get(k), str) and s[k].strip():
            return provider_name(s[k])
    model = s.get("model") or s.get("modelOverride") or ""
    if isinstance(model, str) and "/" in model:
        return provider_name(model.split("/", 1)[0])
    if isinstance(model, str) and model.startswith("claude"):
        return "claude"
    if isinstance(model, str) and model.startswith(("gpt", "o3", "o4", "codex")):
        return "chatgpt"
    return UNKNOWN


# --- subscription split ----------------------------------------------------


@dataclass
class Split:
    provider: str
    window: str
    total: float | None = None
    owner: float = 0.0  # certainly the owner's
    platform: float = 0.0  # platform was active: platform's, may include the owner's
    unknown: float = 0.0  # not watched, or no reading to bracket it
    exact: bool = False
    notes: list[str] = field(default_factory=list)

    def line(self) -> str:
        if self.total is None:
            return "分不出來：" + ("；".join(self.notes) or "帳本沒有這個窗口的讀數")
        if self.exact:
            return (
                f"共 {self.total:g}%：你自己 {self.owner:g}%、平台 {self.platform:g}%"
                "（OpenAI 官方的分 App 數字）"
            )
        parts = [f"共 {self.total:g}%：你自己至少 {self.owner:g}%"]
        parts.append(f"平台最多 {self.platform:g}%（那段時間平台在跑，可能含你同時用的）")
        if self.unknown:
            parts.append(f"{self.unknown:g}% 分不出（那段時間沒在記錄或沒有讀數）")
        return "，".join(parts) + "（估計）"


@dataclass(frozen=True)
class _Reading:
    t: datetime
    used: float
    reset_at: datetime | None


def _readings(rows: list[dict], provider: str, window: str) -> list[_Reading]:
    raw = []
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
            raw.append(_Reading(t, v, _parse_time(r.get("reset_at", ""))))
    raw.sort(key=lambda x: x.t)
    # one observation per cluster of near-simultaneous readings: the latest time,
    # the highest value, the latest known reset time
    out: list[_Reading] = []
    for r in raw:
        if out and r.t - out[-1].t <= SAME_READING:
            last = out[-1]
            out[-1] = _Reading(r.t, max(last.used, r.used), r.reset_at or last.reset_at)
        else:
            out.append(r)
    return out


def _merge(spans: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    out: list[tuple[datetime, datetime]] = []
    for a, b in sorted(spans):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _covered(cov: list[tuple[datetime, datetime]], a: datetime, b: datetime) -> bool:
    return any(x <= a and y >= b for x, y in cov)


def _busy(acts: list[Activity], provider: str, a: datetime, b: datetime) -> bool:
    return any(
        x.provider in (provider, UNKNOWN) and x.start - PAD_BEFORE <= b and x.end + PAD_AFTER >= a
        for x in acts
    )


def subscription_split(
    rows: list[dict], log: Log, provider: str, window: str, now: datetime
) -> Split:
    """Split the current window's total between the owner and the platform."""
    provider = normalize(provider)
    sp = Split(provider, window)
    reads = _readings(rows, provider, window)
    if not reads:
        return sp
    latest = reads[-1]
    if latest.reset_at is not None and latest.reset_at <= now:
        sp.notes.append("上次讀數之後額度已重置，現在用量不明")
        return sp
    # where the current window starts: the last reset time already passed, else a big drop
    passed = [r.reset_at for r in reads if r.reset_at is not None and r.reset_at <= latest.t]
    window_start = max(passed) if passed else None
    if window_start is not None:
        cur = [r for r in reads if r.t >= window_start]
    else:
        cut = 0
        for i in range(1, len(reads)):
            if reads[i].used < reads[i - 1].used - RESET_DROP:
                cut = i
        cur = reads[cut:]  # window start unknown: the first reading's part is unknown
    sp.total = latest.used
    if provider == "chatgpt" and window == "weekly":
        app = [r for r in _readings(rows, provider, "app") if abs(r.t - latest.t) <= APP_PAIR]
        if app and app[-1].used <= sp.total:
            sp.exact = True
            sp.platform = app[-1].used
            sp.owner = round(sp.total - sp.platform, 4)
            return sp
        sp.notes.append("ChatGPT 分 App 讀數不是同時記的，改用估計")
    cov = _merge(log.coverage)

    def file(a: datetime | None, b: datetime, d: float) -> None:
        if d <= 0:
            return
        if a is None:
            sp.unknown += d
        elif _busy(log.activity, provider, a, b):
            sp.platform += d
        elif _covered(cov, a, b):
            sp.owner += d
        else:
            sp.unknown += d

    # the total only moves up within a window; a small dip is rounding between sources
    first = cur[0]
    file(window_start, first.t, first.used)
    level, prev_t = first.used, first.t
    for r in cur[1:]:
        if r.used > level:
            file(prev_t, r.t, r.used - level)
            level = r.used
        prev_t = r.t
    sp.total = level
    if log.bad_lines:
        sp.notes.append(f"活動紀錄有 {log.bad_lines} 行讀不懂，已把「你自己」改算成分不出")
        sp.unknown += sp.owner
        sp.owner = 0.0
    sp.owner, sp.platform, sp.unknown = (round(x, 4) for x in (sp.owner, sp.platform, sp.unknown))
    return sp


# --- paid API cost reports -------------------------------------------------


def daily_costs(report: dict, vendor: str, platform_ids: set[str]) -> dict[str, dict[str, float]]:
    """USD per UTC day and scope from one provider cost report page.

    ``vendor`` is ``anthropic`` (``GET /v1/organizations/cost_report`` grouped by
    ``workspace_id``; amounts are cents as decimal strings) or ``openai``
    (``GET /v1/organization/costs`` grouped by ``project_id`` or ``api_key_id``;
    ``amount.value`` in dollars). Lines whose id is in ``platform_ids`` are the
    platform's; everything else, including the default workspace, is personal.
    Raises ValueError on anything it does not recognise, including a partial page.
    """
    if vendor not in ("anthropic", "openai"):
        raise ValueError(f"unknown vendor {vendor!r}")
    if report.get("has_more"):
        raise ValueError("the report has more pages: fetch them all and merge first")
    days: dict[str, dict[str, float]] = {}
    for bucket in report.get("data") or []:
        if vendor == "anthropic":
            start = _parse_time(str(bucket["starting_at"]))
            if start is None:
                raise ValueError(f"bad bucket time {bucket['starting_at']!r}")
        else:
            start = datetime.fromtimestamp(int(bucket["start_time"]), UTC)
        day = start.astimezone(UTC).strftime("%Y-%m-%d")
        slot = days.setdefault(day, {"platform": 0.0, "personal": 0.0})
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
            slot["platform" if ids & platform_ids else "personal"] += usd
    return days


def import_costs(
    spend_path: Path, vendor: str, days: dict[str, dict[str, float]]
) -> dict[tuple[str, str], float]:
    """Merge daily costs into ``<vendor>-api-costs.json`` and rewrite the month rows.

    Days in a newer import replace the same days from older ones, so importing
    1–10 Dec and then 11–20 Dec keeps both. Months follow UTC days.
    """
    store_path = spend_path.with_name(f"{vendor}-api-costs.json")
    store: dict = {}
    if store_path.exists():
        store = json.loads(store_path.read_text(encoding="utf-8"))
    store.update(days)
    totals: dict[tuple[str, str], float] = {}
    for day, scopes in store.items():
        for scope, usd in scopes.items():
            key = (day[:7], scope)
            totals[key] = totals.get(key, 0.0) + float(usd)
    _atomic_write(store_path, json.dumps(store, indent=1, sort_keys=True) + "\n")
    _write_month_rows(spend_path, vendor, totals)
    return totals


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write(text)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _write_month_rows(spend_path: Path, vendor: str, totals: dict[tuple[str, str], float]) -> None:
    item = f"{vendor} API"
    old = _rows(spend_path)
    fields = list(SPEND_FIELDS)
    for r in old:
        fields += [k for k in r if k and k not in fields]
    rows = [
        r
        for r in old
        if not (r.get("item") == item and (r.get("note") or "").startswith(AUTO_NOTE))
    ]
    for (month, scope), usd in sorted(totals.items()):
        if usd == 0:
            continue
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

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    _atomic_write(spend_path, buf.getvalue())


# --- command line ----------------------------------------------------------

LEDGER_ENV = "AI_WORKBENCH_LEDGER"  # path of quota-daily.csv, so wrappers work from any folder


def default_ledger() -> Path:
    return Path(os.environ.get(LEDGER_ENV) or "ledger/quota-daily.csv")


def split_lines(
    quota_path: Path, now: datetime, providers: tuple[str, ...] = KNOWN_PROVIDERS
) -> list[str]:
    """One line per provider's weekly window for the usage report."""
    rows = _rows(quota_path)
    log = load_log(quota_path.with_name(ACTIVITY_FILE))
    out = []
    for provider in providers:
        sp = subscription_split(rows, log, provider, "weekly", now)
        if sp.total is None and not sp.notes:
            continue
        if not sp.exact and sp.total is not None and not log.coverage:
            out.append(f"{provider} 每週：平台活動還沒開始記錄，分不出你和平台各用多少")
            continue
        out.append(f"{provider} 每週：{sp.line()}")
        if sp.total is not None:
            out += [f"  {n}" for n in sp.notes]
    return out


def poll(sessions_json: dict, state_path: Path, act_path: Path, now: datetime) -> int:
    """One poll: log activity since the last poll and the stretch it covers."""
    prev = None
    since = now
    if state_path.exists():
        try:
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            prev = saved.get("tokens")
            since = _parse_time(saved.get("at", "")) or now
            if not isinstance(prev, dict):
                prev = None
        except (ValueError, AttributeError):
            prev = None
    acts, snap = sessions_activity(sessions_json, prev, since, now)
    for a in acts:
        log_activity(act_path, a.provider, a.start, a.end, a.task)
    if prev is not None:
        log_coverage(act_path, since, now)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(
        json.dumps({"at": now.isoformat(timespec="seconds"), "tokens": snap}), encoding="utf-8"
    )
    return len(acts)


def _aware(text: str) -> datetime | None:
    try:
        t = datetime.fromisoformat(text.strip())
    except ValueError:
        return None
    return t if t.tzinfo else None


def main(argv: list[str] | None = None) -> int:
    import argparse
    import subprocess
    import sys

    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.attribution")
    p.add_argument("--ledger", help=f"quota-daily.csv (default: ${LEDGER_ENV} or ledger/…)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s_split = sub.add_parser("split", help="show the owner / platform split per provider")
    s_split.add_argument("--provider", action="append")
    s_run = sub.add_parser(
        "run", help="run a platform job (after --) and log it as platform activity"
    )
    s_run.add_argument("provider", choices=KNOWN_PROVIDERS)
    s_run.add_argument("--task", default="")
    s_log = sub.add_parser("log", help="log a finished platform job")
    s_log.add_argument("provider", choices=KNOWN_PROVIDERS)
    s_log.add_argument("--start", required=True, help="ISO time with offset, e.g. …T10:00+08:00")
    s_log.add_argument("--end", required=True)
    s_log.add_argument("--task", default="")
    s_poll = sub.add_parser("poll", help="log OpenClaw sessions that used tokens since last poll")
    s_poll.add_argument("sessions_json", help="output of openclaw sessions --all-agents --json")
    s_poll.add_argument("--state", default="secretary-state/sessions-tokens.json")
    s_cost = sub.add_parser("import-costs", help="file an API cost report under platform/personal")
    s_cost.add_argument("report_json")
    s_cost.add_argument("--vendor", choices=["anthropic", "openai"], required=True)
    s_cost.add_argument("--platform-id", action="append", required=True)
    s_cost.add_argument("--spend", help="spend.csv (default: next to the ledger)")
    argv = list(sys.argv[1:] if argv is None else argv)
    command: list[str] = []
    if "--" in argv:
        cut = argv.index("--")
        argv, command = argv[:cut], argv[cut + 1 :]
    args = p.parse_args(argv)
    if command and args.cmd != "run":
        p.error("only run takes a command after --")
    ledger = Path(args.ledger) if args.ledger else default_ledger()
    act_path = ledger.with_name(ACTIVITY_FILE)
    now = datetime.now(UTC)

    if args.cmd == "split":
        provs = tuple(normalize(x) for x in args.provider) if args.provider else KNOWN_PROVIDERS
        lines = split_lines(ledger, now, provs)
        print("\n".join(lines) if lines else "帳本沒有每週讀數，分不出來")
        return 0
    if args.cmd == "run":
        if not command:
            p.error("run needs a command after --")
        start = datetime.now(UTC)
        try:
            rc = subprocess.call(command)  # noqa: S603 - the owner's own platform job
        finally:
            try:
                log_activity(act_path, args.provider, start, datetime.now(UTC), args.task)
            except OSError as exc:
                print(f"平台活動沒記到（{act_path}）：{exc}", file=sys.stderr)
        return rc
    if args.cmd == "log":
        start, end = _aware(args.start), _aware(args.end)
        if start is None or end is None:
            p.error("--start/--end must be ISO times with an offset, e.g. 2026-12-12T10:00+08:00")
        log_activity(act_path, args.provider, start, end, args.task)
        return 0
    if args.cmd == "poll":
        text = (
            sys.stdin.read()
            if args.sessions_json == "-"
            else Path(args.sessions_json).read_text(encoding="utf-8")
        )
        n = poll(json.loads(text), Path(args.state), act_path, now)
        print(f"記下 {n} 段平台活動")
        return 0
    report = json.loads(Path(args.report_json).read_text(encoding="utf-8"))
    days = daily_costs(report, args.vendor, set(args.platform_id))
    spend = Path(args.spend) if args.spend else ledger.with_name("spend.csv")
    totals = import_costs(spend, args.vendor, days)
    for (month, scope), usd in sorted(totals.items()):
        who = "平台" if scope == "platform" else "你自己"
        print(f"{month} {args.vendor} API {who}：US${usd:,.2f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
