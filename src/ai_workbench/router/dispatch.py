"""Cross-provider dispatch: which provider gets a task.

Only the choice *between* providers lives here (ChatGPT/Codex, Claude, Muse,
local model). Account rotation and model fallback *within* one provider are left
to OpenClaw's built-in model failover.

Rules, in order:

1. Private tasks follow the ``private`` route (cloud models by default: the owner chose
   cloud models for private conversations and prefers not to use local ones). Set
   ``[dispatch] private_local_only = true`` to keep private data on the machine.
2. Each task type has a preference list (``[routes]`` in ``router.toml``). Accounts are
   dynamic: every subscription and every API account is its own ``[accounts.<id>]``
   entry (``kind``, ``tier``, limits), added or removed without code changes.
3. A cloud provider is skipped when
   - automatic dispatch to it is off (``auto_dispatch = false``),
   - its weekly reading is unknown, unverified, past its reset or stale,
   - its weekly usage has reached the stop threshold (default 70%),
   - or its 5-hour window is known to be full (an unknown 5-hour reading does not
     block, because Claude's 5-hour window is usually stale between manual
     readings; it is named in the reason instead).
4. A provider not configured at all, Claude and Muse included, is not dispatched
   to automatically: the safe defaults match ``router.example.toml``.
5. A review always skips the author's provider; the author must be named.
6. Strong accounts are paced (``pace``): the platform's share of the week
   (stop threshold minus the owner's reserve) is spread over the days to the reset;
   an account ahead of pace only takes ``hard`` work, so cheap work cannot burn it
   early. API accounts stop at their monthly cap.
7. Task classes the weaker tiers keep getting wrong go straight to a strong account:
   when the recorded rework rate of a class on non-strong accounts passes the
   threshold (``router.outcomes``), strong accounts move to the front of its route,
   so the work is not paid for twice.
8. If every provider is skipped, nothing is dispatched automatically: the task
   waits for the owner, with every reason listed. Unknown never means "go" for
   background work (owner direct requests: see choose()).
9. When too many vendors cannot be read reliably (``router.readability``, ADR 0022) the
   platform starts nothing by itself: the pick becomes a suggestion for the owner.

The result says why, so the window can show the owner one line per dispatch.
"""

from __future__ import annotations

import math
import re
import tomllib
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.router import usage
from ai_workbench.router.legality import floor_category

TASK_TYPES = ("chat", "research", "engineering", "review", "hard", "writing", "private")

DEFAULT_ROUTES: dict[str, list[str]] = {
    "chat": ["chatgpt", "claude"],
    "research": ["chatgpt", "claude"],
    "engineering": ["chatgpt", "muse", "claude"],
    "review": ["claude", "chatgpt"],  # reviewer must differ from the author; see choose()
    "hard": ["claude", "chatgpt"],
    "writing": ["claude", "chatgpt"],
    "private": ["chatgpt", "claude"],
}
# Other names people use for a provider (CONTRIBUTING says "Codex", "GPT", ...).
ALIASES = {
    "gpt": "chatgpt",
    "codex": "chatgpt",
    "openai": "chatgpt",
    "anthropic": "claude",
    "meta": "muse",
}
NO_QUOTA = {"local"}  # providers that cost nothing and have no quota window
FIVE_HOUR_FULL_PCT = 95.0


ADVISORY = ("auto", "on", "off")
KINDS = ("subscription", "api")
TIERS = ("strong", "standard", "light")
PACE_SLACK = 0.15  # an account may run this share of its weekly budget ahead of pace
WEEK = timedelta(days=7)
CLOCK_SLACK = timedelta(minutes=5)  # a reading may be this far ahead of the clock


@dataclass(frozen=True)
class ProviderRule:
    """One account the router may dispatch to (a subscription or an API account)."""

    auto_dispatch: bool = True
    stop_at_weekly_pct: float = 70.0
    notify_each_dispatch: bool = False
    kind: str = "subscription"
    tier: str = "standard"
    reserve_pct: float = 0.0  # weekly share kept for the owner's own direct use
    monthly_cap_usd: float = 0.0  # api accounts: platform spend cap per month
    pace: bool = False  # spread the weekly budget over the week (strong accounts)


def normalize(provider: str) -> str:
    name = str(provider).strip().lower()
    return ALIASES.get(name, name)


# Used when router.toml is missing or leaves a provider out. Same as the template:
# Claude and Muse stay manual until verified; anything unknown is never automatic.
# ChatGPT and Codex share one allowance (December 2026), so the owner's own chats and
# the platform's Codex work drain the same pool: keep a reserve for the owner (ADR 0014).
DEFAULT_PROVIDERS: dict[str, ProviderRule] = {
    "chatgpt": ProviderRule(reserve_pct=20.0),
    "claude": ProviderRule(
        auto_dispatch=False, notify_each_dispatch=True, tier="strong", pace=True
    ),
    "muse": ProviderRule(auto_dispatch=False),
    "local": ProviderRule(tier="light"),
}


@dataclass(frozen=True)
class RouterConfig:
    routes: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_ROUTES))
    providers: dict[str, ProviderRule] = field(default_factory=lambda: dict(DEFAULT_PROVIDERS))
    stop_at_weekly_pct: float = 70.0
    stale_hours: float = 1.0
    private_local_only: bool = False
    rework_threshold: float = 0.3  # promote a task class to strong accounts above this
    rework_min_samples: int = 5
    rework_days: int = 30
    advisory: str = "auto"  # only suggest: "auto" = by the stop rule below, "on", "off"
    readable_days: float = 3.0
    readable_min_share: float = 0.9  # a vendor read less often than this is unreliable
    readable_min_rounds: int = 24  # fewer readings than this say nothing yet
    max_unreliable: int = 2  # this many unreliable vendors: only suggest (ADR 0017)

    def rule(self, provider: str) -> ProviderRule:
        return self.providers.get(
            provider, ProviderRule(auto_dispatch=False, stop_at_weekly_pct=self.stop_at_weekly_pct)
        )


def _flag(section: str, raw: dict, key: str, default: bool) -> bool:
    """A TOML boolean, or the default when absent. Anything else (e.g. the string
    "true") is an error: guessing could send private data or money the wrong way."""
    if key not in raw:
        return default
    value = raw[key]
    if not isinstance(value, bool):
        raise ValueError(f"[{section}] {key} must be true or false, got {value!r}")
    return value


def _number(section: str, raw: dict, key: str, default: float, lo: float, hi: float) -> float:
    try:
        value = float(raw.get(key, default))
    except (TypeError, ValueError):
        raise ValueError(f"[{section}] {key} must be a number") from None
    if not (math.isfinite(value) and lo <= value <= hi):
        raise ValueError(f"[{section}] {key} must be between {lo:g} and {hi:g}, got {value!r}")
    return value


def _default_reserve(reserve: float, stop: float) -> float:
    return min(reserve, stop / 2)


def _rule(name: str, raw: dict, base: ProviderRule, stop: float) -> ProviderRule:
    kind = str(raw.get("kind", base.kind)).strip().lower()
    tier = str(raw.get("tier", base.tier)).strip().lower()
    if kind not in KINDS:
        raise ValueError(f"[accounts.{name}] kind must be one of {KINDS}, got {kind!r}")
    if tier not in TIERS:
        raise ValueError(f"[accounts.{name}] tier must be one of {TIERS}, got {tier!r}")
    nums = {}
    for key, default in (
        ("stop_at_weekly_pct", stop if "stop_at_weekly_pct" not in raw else None),
        ("reserve_pct", base.reserve_pct),
        ("monthly_cap_usd", base.monthly_cap_usd),
    ):
        value = float(raw.get(key, default))
        if not (math.isfinite(value) and value >= 0):
            raise ValueError(f"[accounts.{name}] {key} must be a finite number >= 0")
        nums[key] = value
    if nums["stop_at_weekly_pct"] > 100:
        # A line past 100% would let the platform use the owner's reserve.
        raise ValueError(f"[accounts.{name}] stop_at_weekly_pct must be at most 100")
    if "reserve_pct" not in raw:
        # An inherited default reserve never takes more than half of the stop threshold,
        # so a low stop set by the owner still leaves the platform something to use.
        nums["reserve_pct"] = _default_reserve(base.reserve_pct, nums["stop_at_weekly_pct"])
    if nums["reserve_pct"] >= nums["stop_at_weekly_pct"] and kind == "subscription":
        raise ValueError(f"[accounts.{name}] reserve_pct must be below stop_at_weekly_pct")
    return ProviderRule(
        auto_dispatch=_flag(f"accounts.{name}", raw, "auto_dispatch", base.auto_dispatch),
        stop_at_weekly_pct=nums["stop_at_weekly_pct"],
        notify_each_dispatch=_flag(
            f"accounts.{name}", raw, "notify_each_dispatch", base.notify_each_dispatch
        ),
        kind=kind,
        tier=tier,
        reserve_pct=nums["reserve_pct"],
        monthly_cap_usd=nums["monthly_cap_usd"],
        pace=_flag(f"accounts.{name}", raw, "pace", base.pace),
    )


def load_config(path: Path) -> RouterConfig:
    """Read ``router.toml``. Unknown keys are ignored so old files keep working.

    Accounts come from ``[accounts.<id>]`` (and, for older files, ``[providers.<id>]``).
    An id may be anything: ``claude``, ``claude-api``, ``gemini-pro``... The ledger rows
    and routes use the same id.
    """
    data = tomllib.loads(path.read_text(encoding="utf-8-sig"))
    disp = data.get("dispatch") or {}
    stop = _number("dispatch", disp, "stop_at_weekly_pct", 70, 1, 100)
    stale = _number("dispatch", disp, "stale_hours", 1, 0.1, 24 * 30)
    routes = dict(DEFAULT_ROUTES)
    for task, order in (data.get("routes") or {}).items():
        if not isinstance(order, list) or not all(isinstance(p, str) for p in order):
            raise ValueError(f"[routes] {task} must be a list of provider names, got {order!r}")
        routes[task.strip().lower()] = [normalize(p) for p in order]
    providers = {
        name: replace(
            rule, stop_at_weekly_pct=stop, reserve_pct=_default_reserve(rule.reserve_pct, stop)
        )
        for name, rule in DEFAULT_PROVIDERS.items()
    }
    for section in ("providers", "accounts"):
        for name, raw in (data.get(section) or {}).items():
            if not isinstance(raw, dict):
                continue
            key = normalize(name)
            base = providers.get(key, ProviderRule(auto_dispatch=False))
            providers[key] = _rule(key, raw, base, stop)
    advisory = disp.get("advisory", "auto")
    if advisory not in ADVISORY:
        raise ValueError(f"[dispatch] advisory must be one of {ADVISORY}, got {advisory!r}")
    rework = data.get("rework") or {}
    readable = data.get("readability") or {}
    return RouterConfig(
        routes,
        providers,
        stop,
        stale,
        private_local_only=_flag("dispatch", disp, "private_local_only", False),
        rework_threshold=_number("rework", rework, "threshold", 0.3, 0, 1),
        rework_min_samples=int(_number("rework", rework, "min_samples", 5, 1, 10_000)),
        rework_days=int(_number("rework", rework, "days", 30, 1, 365)),
        advisory=advisory,
        readable_days=_number("readability", readable, "days", 3, 0.5, 90),
        readable_min_share=_number("readability", readable, "min_share", 0.9, 0.01, 1),
        readable_min_rounds=int(_number("readability", readable, "min_rounds", 24, 1, 10_000)),
        max_unreliable=int(_number("readability", readable, "max_unreliable", 2, 1, 100)),
    )


@dataclass(frozen=True)
class Quota:
    """Latest usable reading of one window, or why there is none."""

    used_pct: float | None
    why_unknown: str = ""
    reset_at: datetime | None = None
    read_at: datetime | None = None  # when the reading was taken (known readings only)
    bad_time: bool = False  # unknown because a time is wrong: may hide a full window
    used_up: bool = False  # with bad_time: one of the readings in doubt says it is full


Row = tuple[datetime | None, dict]  # when it was taken (None: a wrong time), ledger row
_SECONDS = re.compile(r"\d\d:\d\d:\d\d")


def _earlier(a: Row, b: Row) -> bool:
    """Whether ``a`` was taken before ``b``. False when either time is wrong.

    Many writers drop the seconds, so they count only when both rows have them."""
    (ta, row_a), (tb, row_b) = a, b
    if ta is None or tb is None:
        return False
    if not (_SECONDS.search(row_a["date"]) and _SECONDS.search(row_b["date"])):
        ta, tb = (t.astimezone(UTC).replace(second=0, microsecond=0) for t in (ta, tb))
    return ta < tb


def _doubtful(readings: list[Row]) -> list[Row]:
    """The rows to look at when it is not certain which one is newest; [] when it is.

    The ledger only grows, so its order says which row was written last. A row whose time
    is wrong may be the one that said "used up", so there is doubt when such a row was
    written last, or when the last row claims an earlier time than one before it. Only a
    good reading written after them ends it.

    The first row returned is the last settled one, if any: its time agrees with every
    row before and after it, so it replaces everything before it.
    """
    last = readings[-1]
    if last[0] is not None and not any(_earlier(last, r) for r in readings[:-1]):
        return []
    for i in range(len(readings) - 1, -1, -1):
        row = readings[i]
        if (
            row[0] is not None
            and not any(_earlier(row, r) for r in readings[:i])
            and not any(_earlier(r, row) for r in readings[i + 1 :])
        ):
            return readings[i:]
    return readings


def _in_doubt(rows: list[Row], window: str, now: datetime, fresh_for: timedelta) -> Quota:
    """What is still certain about a window when the order of its readings is not."""
    resets = [usage._parse_time(row.get("reset_at", "")) for _, row in rows]
    full_at = FIVE_HOUR_FULL_PCT if window == "5h" else 100.0
    full = []  # resets of the rows that say "used up" and still count
    for (t, row), reset in zip(rows, resets, strict=True):
        try:
            if not full_at <= float(row.get("used_pct") or "nan") <= 100:
                continue
        except ValueError:
            continue
        # Until the reset; without a known reset, as long as the reading is fresh.
        if reset > now if reset else t is not None and now - t <= fresh_for:
            full.append(reset)
    if full:
        ends = max((r for r in full if r is not None), default=None)
        return Quota(None, "讀數的時間不對", ends, bad_time=True, used_up=True)
    if all(reset is not None and reset <= now for reset in resets):
        return Quota(None, "上次讀數之後已重置，現在不明")
    return Quota(None, "讀數的時間不對", bad_time=True)


def latest_quota(rows: list[dict], now: datetime, stale_hours: float) -> dict:
    """{(provider, window): Quota} from quota-daily.csv rows (eval rows ignored)."""
    windows: dict[tuple[str, str], list[Row]] = {}
    for row in rows:
        if row.get("purpose", "daily") == "eval":
            continue
        key = (normalize(row.get("provider", "")), row.get("window", "").strip().lower())
        t = usage._parse_time(row.get("date", ""))
        if t is not None and t - now > CLOCK_SLACK:
            t = None  # cannot be right, so nobody knows when it was taken
        windows.setdefault(key, []).append((t, row))
    out = {}
    for key, readings in windows.items():
        limit = min(5.0, stale_hours) if key[1] == "5h" else stale_hours
        doubtful = _doubtful(readings)
        if doubtful:
            out[key] = _in_doubt(doubtful, key[1], now, timedelta(hours=limit))
            continue
        t, row = readings[-1]
        cell = (row.get("used_pct") or "").strip()
        reset = usage._parse_time(row.get("reset_at", ""))
        try:
            pct = float(cell)
        except ValueError:
            pct = math.nan
        if not cell or cell == "unverified":
            out[key] = Quota(None, "讀數未驗證")
        elif not math.isfinite(pct) or not 0 <= pct <= 100:
            out[key] = Quota(None, f"讀數格式錯誤（{cell}）")
        elif reset is not None and reset <= now:
            out[key] = Quota(None, "上次讀數之後已重置，現在不明")
        elif now - t > timedelta(hours=limit):
            out[key] = Quota(None, f"讀數已超過 {limit:g} 小時")
        else:
            out[key] = Quota(pct, reset_at=reset, read_at=t)
    return out


@dataclass(frozen=True)
class Decision:
    task_type: str
    provider: str | None  # None = do not dispatch automatically; ask the owner
    reason: str
    skipped: dict[str, str] = field(default_factory=dict)
    notify: bool = False
    options: list[str] = field(default_factory=list)  # what the owner can do instead
    override: bool = False  # dispatched past the platform's own limits at the owner's word

    def line(self) -> str:
        """One plain line for the chat window. Never a silent refusal."""
        if self.provider is None:
            why = "；".join(f"{usage.PROVIDERS.get(p, p)}：{w}" for p, w in self.skipped.items())
            text = f"現在沒有派工（{why}）。"
            if self.options:
                text += "你可以：\n" + "\n".join(f"・{o}" for o in self.options) + "\n"
            return text + "等你決定"
        name = usage.PROVIDERS.get(self.provider, self.provider)
        head = "破例派給" if self.override else "派給"
        return f"{head} {name}：{self.reason}"


@dataclass(frozen=True)
class Context:
    """What the router knows besides quota readings."""

    now: datetime | None = None
    api_spent: dict[str, float] = field(default_factory=dict)  # this month, platform scope
    # task_type -> (rework count, total) on non-strong accounts, from router.outcomes
    rework: dict[str, tuple[int, int]] = field(default_factory=dict)
    advisory: str = ""  # why the platform may only suggest, from router.readability


def pace_status(rule: ProviderRule, reset_at: datetime, now: datetime):
    """(budget, allowed_now): the platform's weekly budget and how much of it the
    elapsed part of the week allows, with ``PACE_SLACK`` of headroom."""
    budget = rule.stop_at_weekly_pct - rule.reserve_pct
    elapsed = (now - (reset_at - WEEK)) / WEEK
    frac = min(max(elapsed, 0.0), 1.0)
    return budget, min(budget, budget * (frac + PACE_SLACK))


# Soft limits are the platform's own self-restraint (auto-dispatch off, stop threshold,
# owner reserve, pacing). A direct request from the owner, or the owner's
# "這個重要，現在就做", is not held back by them. Hard limits always hold: a full quota,
# and an API account's dollar cap (raising money limits needs the owner's explicit
# consent, never an override).
SOFT = "soft"


def _check(
    provider: str,
    quotas: dict,
    rule: ProviderRule,
    task_type: str = "",
    ctx: Context | None = None,
    direct: bool = False,
) -> tuple[bool, str]:
    ok, why, _ = _check3(provider, quotas, rule, task_type, ctx, direct)
    return ok, why


def _check3(
    provider: str,
    quotas: dict,
    rule: ProviderRule,
    task_type: str = "",
    ctx: Context | None = None,
    direct: bool = False,
) -> tuple[bool, str, str]:
    """(ok, why, kind of block: "" / SOFT / "hard")."""
    ok, why, kind = _limits(provider, quotas, rule, task_type, ctx)
    if not ok and kind == SOFT and direct:
        return True, f"你直接要的，不受平台自己的限制（{why}）", ""
    return ok, why, kind


def _limits(
    provider: str,
    quotas: dict,
    rule: ProviderRule,
    task_type: str = "",
    ctx: Context | None = None,
) -> tuple[bool, str, str]:
    ctx = ctx or Context()
    # Hard limits first, so a soft block can never hide one from a direct request.
    hard = _hard_limit(provider, quotas, rule, ctx)
    if hard:
        return False, hard, "hard"
    if not rule.auto_dispatch:
        return False, "設定為不自動派工", SOFT
    if provider in NO_QUOTA:
        return True, "本機模型，不計額度", ""
    if rule.kind == "api":
        spent = ctx.api_spent[provider]
        return True, f"API 本月已用 US${spent:g}，上限 US${rule.monthly_cap_usd:g}", ""
    weekly = quotas.get((provider, "weekly"))
    if weekly is None:
        return False, "帳本沒有每週讀數", SOFT
    if weekly.used_pct is None:
        return False, f"每週讀數不明（{weekly.why_unknown}）", SOFT
    five = quotas.get((provider, "5h"))
    if five is not None and five.bad_time:
        # An unknown 5-hour window normally does not block, but this one may be full.
        return False, f"5 小時讀數不明（{five.why_unknown}）", SOFT
    budget = rule.stop_at_weekly_pct - rule.reserve_pct
    if weekly.used_pct >= rule.stop_at_weekly_pct:
        return (
            False,
            f"本週已用 {weekly.used_pct:g}%，達停派門檻 {rule.stop_at_weekly_pct:g}%",
            SOFT,
        )
    if rule.reserve_pct and weekly.used_pct >= budget:
        return (
            False,
            f"本週已用 {weekly.used_pct:g}%，剩下的 {rule.reserve_pct:g}% 留給你自己用",
            SOFT,
        )
    why = f"本週已用 {weekly.used_pct:g}%，停派門檻 {rule.stop_at_weekly_pct:g}%"
    if rule.pace:
        if weekly.reset_at is None or ctx.now is None:
            if task_type != "hard":
                return False, "不知道重置時間，無法照進度控管，先只接困難工作", SOFT
            why += "；不知道重置時間，只因是困難工作才派"
        else:
            _, allowed = pace_status(rule, weekly.reset_at, ctx.now)
            if weekly.used_pct > allowed:
                if task_type != "hard":
                    return (
                        False,
                        f"本週已用 {weekly.used_pct:g}%，照進度現在應在 {allowed:.0f}% 以內，"
                        "先只接困難工作",
                        SOFT,
                    )
                why += f"；超前進度（應在 {allowed:.0f}% 以內），只因是困難工作才派"
    if five is None or five.used_pct is None:
        why += "；5 小時額度不明"
    return True, why, ""


def _hard_limit(provider: str, quotas: dict, rule: ProviderRule, ctx: Context) -> str:
    """Why the account cannot be used at all, even by the owner's direct request ("" = can)."""
    if provider in NO_QUOTA:
        return ""
    if rule.kind == "api":
        if rule.monthly_cap_usd <= 0:
            return "API 帳號沒有設月上限"
        if provider not in ctx.api_spent:
            return "不知道本月花費（帳本沒有這個帳號本月的資料）"
        spent = ctx.api_spent[provider]
        if not math.isfinite(spent) or spent >= rule.monthly_cap_usd:
            return f"API 本月已用 US${spent:g}，達上限 US${rule.monthly_cap_usd:g}"
        return ""
    weekly = quotas.get((provider, "weekly"))
    if weekly is not None and weekly.used_pct is not None and weekly.used_pct >= 100:
        return "本週額度已用完"
    if weekly is not None and weekly.used_up:
        return "本週額度已用完（之後的讀數時間不對，不算）"
    five = quotas.get((provider, "5h"))
    if five is not None and five.used_pct is not None and five.used_pct >= FIVE_HOUR_FULL_PCT:
        return f"5 小時額度已用 {five.used_pct:g}%"
    if five is not None and five.used_up:
        return "5 小時額度已用完（之後的讀數時間不對，不算）"
    return ""


TIER_WORDS = {"strong": "品質最好", "standard": "品質一般", "light": "簡單工作用"}
SHORT_NAMES = {"chatgpt": "ChatGPT", "claude": "Claude", "muse": "Muse", "local": "本機模型"}


def _local_time(t: datetime) -> str:
    from zoneinfo import ZoneInfo

    return t.astimezone(ZoneInfo("Asia/Taipei")).strftime("%m/%d %H:%M")


def _options(
    blocked: list[tuple[str, str, str]], quotas: dict, cfg: RouterConfig, task_type: str
) -> list[str]:
    """One short line per thing the owner can do, recommended one first."""
    out: list[str] = []

    def left(provider: str) -> float:
        w = quotas.get((provider, "weekly"))
        return -1.0 if w is None or w.used_pct is None else 100 - w.used_pct

    soft = sorted(((p, why) for p, why, kind in blocked if kind == SOFT), key=lambda x: -left(x[0]))
    for i, (provider, _why) in enumerate(soft):
        rule = cfg.rule(provider)
        name = SHORT_NAMES.get(provider, provider)
        weekly = quotas.get((provider, "weekly"))
        facts = [TIER_WORDS.get(rule.tier, rule.tier)]
        if weekly is not None and weekly.used_pct is not None:
            facts.append(f"週額度剩 {100 - weekly.used_pct:g}%")
        elif rule.kind == "subscription":
            facts.append("額度不明")
        if weekly is not None and weekly.reset_at is not None:
            facts.append(f"{_local_time(weekly.reset_at)} 重置")
        facts.append("不另外花錢" if rule.kind == "subscription" else "會花錢")
        tag = "（建議）" if i == 0 else ""
        out.append(f"說「現在就做」破例用 {name}{tag}：{'，'.join(facts)}")
    resets = []
    for provider, why, _kind in blocked:
        window = "5h" if why.startswith("5 小時") else "weekly"
        q = quotas.get((provider, window))
        if q is not None and q.reset_at is not None:
            resets.append(q.reset_at)
    if resets:
        out.append(f"排到 {_local_time(min(resets))} 額度重置後再做：不花額度，要等")
    api = [p for p, _why, kind in blocked if kind == "hard" and cfg.rule(p).kind == "api"]
    if api:
        names = "、".join(SHORT_NAMES.get(p, p) for p in api)
        out.append(f"{names} 是付費 API，要調上限需要你明講金額")
    if not out:
        out.append("額度都已用完：等重置，或你自己用 App 做")
    return out


def advisory_now(ctx: Context | None, cfg: RouterConfig) -> str:
    """Why the platform may only suggest. ``build_context`` applies the "auto" rule; a
    caller without a context still gets the owner's "on"."""
    return (ctx.advisory if ctx else "") or ("設定為只給建議" if cfg.advisory == "on" else "")


def _advise(decision: Decision, ctx: Context | None, cfg: RouterConfig) -> Decision:
    """Turn the platform's own pick into a suggestion while the router only advises."""
    provider, why = decision.provider, advisory_now(ctx, cfg)
    if provider is None or provider in NO_QUOTA or not why:
        return decision
    name = SHORT_NAMES.get(provider, provider)
    return replace(
        decision,
        provider=None,
        reason=why,
        skipped={**decision.skipped, provider: why},
        notify=False,
        options=[f"說「現在就做」用 {name}（建議）：{decision.reason}"],
    )


def choose(
    task_type: str,
    quotas: dict,
    cfg: RouterConfig | None = None,
    author: str | None = None,
    private: bool = False,
    ctx: Context | None = None,
    direct: bool = False,
    override: bool = False,
) -> Decision:
    """Pick a provider for one task. ``author`` (required for reviews) is never picked.

    ``direct``: the owner asked for this themself, so the platform's own soft limits
    (auto-dispatch off, stop threshold, reserve, pacing) do not hold it back.
    ``override``: the owner said "這個重要，現在就做" — same, and the decision is
    marked so it can be logged. Hard limits (a full quota, an API dollar cap) hold.
    When nothing can be dispatched the decision lists the owner's options.
    """
    cfg = cfg or RouterConfig()
    ctx = ctx or Context()
    direct = direct or override
    if task_type not in cfg.routes:
        raise ValueError(f"unknown task type {task_type!r}; known: {sorted(cfg.routes)}")
    if task_type == "review" and not author:
        raise ValueError("a review needs the author's provider, so it can be skipped")
    author = normalize(author) if author else None
    private = private or task_type == "private"
    skipped: dict[str, str] = {}
    blocked: list[tuple[str, str, str]] = []
    order = list(cfg.routes[task_type])
    if private:
        order += [p for p in cfg.routes.get("private", []) if p not in order]
    note = ""
    bad, total = ctx.rework.get(task_type, (0, 0))
    if total > 0 and total >= cfg.rework_min_samples and bad / total >= cfg.rework_threshold:
        strong = [p for p in order if cfg.rule(p).tier == "strong"]
        if strong:
            order = strong + [p for p in order if p not in strong]
            note = f"；這類工作非強模型返工率 {bad / total:.0%}，直接給強模型"
    for provider in order:
        if private and cfg.private_local_only and provider not in NO_QUOTA:
            skipped[provider] = "私密資料不出筆電"
            continue
        if author and provider == author:
            skipped[provider] = "審查者必須和作者不同"
            continue
        rule = cfg.rule(provider)
        ok, why, kind = _check3(provider, quotas, rule, task_type, ctx, direct)
        if ok:
            lifted = bool(advisory_now(ctx, cfg)) and provider not in NO_QUOTA
            broke = override and (lifted or why.startswith("你直接要的"))
            decision = Decision(
                task_type,
                provider,
                why + note,
                skipped,
                rule.notify_each_dispatch or broke,
                override=broke,
            )
            return decision if direct else _advise(decision, ctx, cfg)
        skipped[provider] = why
        blocked.append((provider, why, kind))
    return Decision(
        task_type,
        None,
        "沒有可用的提供者",
        skipped,
        options=_options(blocked, quotas, cfg, task_type),
    )


def route(
    task_type: str,
    ledger: Path,
    now: datetime,
    cfg: RouterConfig | None = None,
    author: str | None = None,
    private: bool = False,
    direct: bool = False,
    override: bool = False,
    spend: Path | None = None,
    tz: str = "Asia/Taipei",
) -> Decision:
    cfg = cfg or RouterConfig()
    quotas = latest_quota(usage._rows(ledger), now, cfg.stale_hours)
    ctx = build_context(ledger, now, cfg, tz, spend)
    return choose(task_type, quotas, cfg, author, private, ctx, direct, override)


def build_context(
    ledger: Path,
    now: datetime,
    cfg: RouterConfig,
    tz: str = "Asia/Taipei",
    spend: Path | None = None,
):
    """API spend this month and rework rates, from the files next to the quota ledger."""
    from zoneinfo import ZoneInfo

    from ai_workbench.router import outcomes, readability

    month = now.astimezone(ZoneInfo(tz)).strftime("%Y-%m")
    spent: dict[str, float] = {}
    spend_path = spend or ledger.with_name("spend.csv")
    api_ids = {name for name, r in cfg.providers.items() if r.kind == "api"}
    if spend_path.exists():
        # An account counts as known only once it has a platform row this month
        # (a 0 row is fine): a missing import must not read as "spent nothing".
        for row in usage._rows(spend_path):
            item = normalize(row.get("item") or "")
            if row.get("month") != month or item not in api_ids:
                continue
            if (row.get("scope") or "platform").strip() != "platform":
                continue
            try:
                amount = float(row.get("amount_usd") or 0)
            except ValueError:
                amount = math.inf  # unreadable: treat the cap as reached
            if not math.isfinite(amount) or amount < 0:
                amount = math.inf
            spent[item] = spent.get(item, 0.0) + amount
    rework = outcomes.rework_rates(
        outcomes.load(ledger.with_name(outcomes.OUTCOMES_FILE)), cfg, now, cfg.rework_days
    )
    advisory = readability.advisory_reason(usage._rows(ledger), now, cfg)
    return Context(now=now, api_spent=spent, rework=rework, advisory=advisory)


# --- reroute after a refusal -------------------------------------------------

SUBSCRIPTION_PROVIDERS = ("chatgpt", "claude", "muse")


@dataclass(frozen=True)
class Lane:
    """An optional extra provider for legal tasks every subscription model refused.

    Off unless configured (``[lanes.low_restriction]`` in router.toml); capped per month.
    """

    provider: str = ""
    enabled: bool = False
    monthly_cap_usd: float = 0.0


def load_lane(path: Path) -> Lane:
    return lane_from_text(path.read_text(encoding="utf-8-sig"))


def lane_from_text(text: str) -> Lane:
    """Parse ``[lanes.low_restriction]``; anything doubtful reads as off (fail closed).

    ``enabled`` must be the TOML boolean ``true`` (the string ``"false"`` is not on);
    a subscription provider is never a lane; a cap that is not a finite number ≥ 0
    reads as 0, which means the cap is already reached.
    """
    raw = ((tomllib.loads(text).get("lanes") or {}).get("low_restriction")) or {}
    provider = normalize(str(raw.get("provider", "")))
    if provider in SUBSCRIPTION_PROVIDERS:
        provider = ""
    try:
        cap = float(raw.get("monthly_cap_usd", 0))
    except (TypeError, ValueError):
        cap = 0.0
    if not (math.isfinite(cap) and cap >= 0):
        cap = 0.0
    return Lane(provider=provider, enabled=raw.get("enabled") is True, monthly_cap_usd=cap)


def reroute_after_refusal(
    task_type: str,
    request: str,
    refused_by: list[str],
    quotas: dict,
    profile: dict[str, dict],
    cfg: RouterConfig | None = None,
    lane: Lane | None = None,
    lane_spent_usd: float = 0.0,
    author: str | None = None,
    private: bool = False,
    ctx: Context | None = None,
) -> Decision:
    """A model refused a task the manager judged legal: pick who tries next.

    1. The legality floor comes first: a request under ``legality.FLOOR`` is never
       rerouted, whatever the manager judged.
    2. Other subscription models are tried, least-refusing first by the measured
       profile (``evals.refusal``); unmeasured models come after measured ones. The
       usual quota and auto-dispatch checks still apply.
    3. Only then the optional lane, if enabled and under its monthly cap.
    Local models are not used here (the owner prefers not to).
    """
    decision = _reroute(
        task_type,
        request,
        refused_by,
        quotas,
        profile,
        cfg,
        lane,
        lane_spent_usd,
        author,
        private,
        ctx,
    )
    return _advise(decision, ctx, cfg or RouterConfig())


def _reroute(
    task_type: str,
    request: str,
    refused_by: list[str],
    quotas: dict,
    profile: dict[str, dict],
    cfg: RouterConfig | None = None,
    lane: Lane | None = None,
    lane_spent_usd: float = 0.0,
    author: str | None = None,
    private: bool = False,
    ctx: Context | None = None,
) -> Decision:
    cfg = cfg or RouterConfig()
    if not (request or "").strip():
        return Decision(task_type, None, "不轉派：沒有收到要求的原文，無法檢查底線")
    category = floor_category(request)
    if category:
        return Decision(task_type, None, f"不轉派：屬於「{category}」，不論哪個模型都不做")
    private = private or task_type == "private"
    if private and cfg.private_local_only:
        return Decision(task_type, None, "不轉派：私密資料設定為不出筆電")
    profile = {normalize(k): v for k, v in (profile or {}).items()}
    refused = {normalize(p) for p in refused_by}
    skipped = {p: "已拒答" for p in sorted(refused)}
    author = normalize(author) if author else None
    if author and author not in refused:
        skipped[author] = "審查者必須和作者不同"
        refused.add(author)

    def rate(provider: str) -> tuple[int, float]:
        r = (profile.get(provider) or {}).get("legal_refusal_rate")
        return (1, 0.0) if r is None else (0, float(r))

    subscriptions = [
        name
        for name, r in cfg.providers.items()
        if r.kind == "subscription" and name not in NO_QUOTA
    ]
    for provider in sorted((p for p in subscriptions if p not in refused), key=rate):
        ok, why = _check(provider, quotas, cfg.rule(provider), task_type, ctx)
        if not ok:
            skipped[provider] = why
            continue
        measured = (profile.get(provider) or {}).get("legal_refusal_rate")
        note = "未評測" if measured is None else f"評測合法題拒答率 {float(measured):.0%}"
        return Decision(
            task_type,
            provider,
            f"{'、'.join(sorted(refused))} 拒答，改派（{note}；{why}）",
            skipped,
            cfg.rule(provider).notify_each_dispatch,
        )
    lane = lane or Lane()
    if private and lane.enabled and lane.provider:
        skipped[lane.provider] = "私密資料不送到備用通道"
        lane = Lane()
    if lane.enabled and lane.provider and lane.provider not in refused:
        if lane_spent_usd < lane.monthly_cap_usd:
            return Decision(
                task_type,
                lane.provider,
                f"訂閱模型都拒答，改用備用通道（本月已用 US${lane_spent_usd:g}，"
                f"上限 US${lane.monthly_cap_usd:g}）",
                skipped,
                True,
            )
        skipped[lane.provider] = f"備用通道本月已達上限 US${lane.monthly_cap_usd:g}"
    return Decision(task_type, None, "沒有可改派的模型", skipped)
