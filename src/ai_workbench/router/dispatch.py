"""Cross-provider dispatch: which provider gets a task.

Only the choice *between* providers lives here (ChatGPT/Codex, Claude, Muse,
local model). Account rotation and model fallback *within* one provider are left
to OpenClaw's built-in model failover.

Rules, in order:

1. Private data goes to the local model and nowhere else.
   A task of any type can be marked private (``private=True``) with the same effect.
2. Each task type has a preference list (``[routes]`` in ``router.toml``).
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
6. If every provider is skipped, nothing is dispatched automatically: the task
   waits for the owner, with every reason listed. Unknown never means "go".

The result says why, so the window can show the owner one line per dispatch.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from ai_workbench.router import usage

TASK_TYPES = ("chat", "research", "engineering", "review", "hard", "writing", "private")

DEFAULT_ROUTES: dict[str, list[str]] = {
    "chat": ["chatgpt", "claude"],
    "research": ["chatgpt", "claude"],
    "engineering": ["chatgpt", "muse", "claude"],
    "review": ["claude", "chatgpt"],  # reviewer must differ from the author; see choose()
    "hard": ["claude", "chatgpt"],
    "writing": ["claude", "chatgpt"],
    "private": ["local"],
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


@dataclass(frozen=True)
class ProviderRule:
    auto_dispatch: bool = True
    stop_at_weekly_pct: float = 70.0
    notify_each_dispatch: bool = False


def normalize(provider: str) -> str:
    name = str(provider).strip().lower()
    return ALIASES.get(name, name)


# Used when router.toml is missing or leaves a provider out. Same as the template:
# Claude and Muse stay manual until verified; anything unknown is never automatic.
DEFAULT_PROVIDERS: dict[str, ProviderRule] = {
    "chatgpt": ProviderRule(),
    "claude": ProviderRule(auto_dispatch=False, notify_each_dispatch=True),
    "muse": ProviderRule(auto_dispatch=False),
    "local": ProviderRule(),
}


@dataclass(frozen=True)
class RouterConfig:
    routes: dict[str, list[str]] = field(default_factory=lambda: dict(DEFAULT_ROUTES))
    providers: dict[str, ProviderRule] = field(default_factory=lambda: dict(DEFAULT_PROVIDERS))
    stop_at_weekly_pct: float = 70.0
    stale_hours: float = 24.0

    def rule(self, provider: str) -> ProviderRule:
        return self.providers.get(
            provider, ProviderRule(auto_dispatch=False, stop_at_weekly_pct=self.stop_at_weekly_pct)
        )


def load_config(path: Path) -> RouterConfig:
    """Read ``router.toml``. Unknown keys are ignored so old files keep working."""
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    stop = float((data.get("dispatch") or {}).get("stop_at_weekly_pct", 70))
    stale = float((data.get("dispatch") or {}).get("stale_hours", 24))
    routes = dict(DEFAULT_ROUTES)
    for task, order in (data.get("routes") or {}).items():
        if not isinstance(order, list) or not all(isinstance(p, str) for p in order):
            raise ValueError(f"[routes] {task} must be a list of provider names, got {order!r}")
        routes[task.strip().lower()] = [normalize(p) for p in order]
    providers = {
        name: ProviderRule(rule.auto_dispatch, stop, rule.notify_each_dispatch)
        for name, rule in DEFAULT_PROVIDERS.items()
    }
    for name, raw in (data.get("providers") or {}).items():
        if not isinstance(raw, dict):
            continue
        base = providers.get(normalize(name), ProviderRule(auto_dispatch=False))
        providers[normalize(name)] = ProviderRule(
            auto_dispatch=bool(raw.get("auto_dispatch", base.auto_dispatch)),
            stop_at_weekly_pct=float(raw.get("stop_at_weekly_pct", stop)),
            notify_each_dispatch=bool(raw.get("notify_each_dispatch", base.notify_each_dispatch)),
        )
    return RouterConfig(routes, providers, stop, stale)


@dataclass(frozen=True)
class Quota:
    """Latest usable reading of one window, or why there is none."""

    used_pct: float | None
    why_unknown: str = ""


def latest_quota(rows: list[dict], now: datetime, stale_hours: float) -> dict:
    """{(provider, window): Quota} from quota-daily.csv rows (eval rows ignored)."""
    latest: dict[tuple[str, str], tuple[datetime, dict]] = {}
    for row in rows:
        t = usage._parse_time(row.get("date", ""))
        if t is None or row.get("purpose", "daily") == "eval":
            continue
        key = (normalize(row.get("provider", "")), row.get("window", "").strip().lower())
        if key not in latest or t >= latest[key][0]:
            latest[key] = (t, row)
    out = {}
    for key, (t, row) in latest.items():
        cell = (row.get("used_pct") or "").strip()
        reset = usage._parse_time(row.get("reset_at", ""))
        limit = 5.0 if key[1] == "5h" else stale_hours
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
            out[key] = Quota(pct)
    return out


@dataclass(frozen=True)
class Decision:
    task_type: str
    provider: str | None  # None = do not dispatch automatically; ask the owner
    reason: str
    skipped: dict[str, str] = field(default_factory=dict)
    notify: bool = False

    def line(self) -> str:
        """One plain line for the chat window."""
        if self.provider is None:
            why = "；".join(f"{usage.PROVIDERS.get(p, p)}：{w}" for p, w in self.skipped.items())
            return f"沒有自動派工（{why}），等你決定"
        return f"派給 {usage.PROVIDERS.get(self.provider, self.provider)}：{self.reason}"


def _check(provider: str, quotas: dict, rule: ProviderRule) -> tuple[bool, str]:
    if not rule.auto_dispatch:
        return False, "設定為不自動派工"
    if provider in NO_QUOTA:
        return True, "本機模型，不計額度"
    weekly = quotas.get((provider, "weekly"))
    if weekly is None:
        return False, "帳本沒有每週讀數"
    if weekly.used_pct is None:
        return False, f"每週讀數不明（{weekly.why_unknown}）"
    if weekly.used_pct >= rule.stop_at_weekly_pct:
        return False, f"本週已用 {weekly.used_pct:g}%，達停派門檻 {rule.stop_at_weekly_pct:g}%"
    why = f"本週已用 {weekly.used_pct:g}%，停派門檻 {rule.stop_at_weekly_pct:g}%"
    five = quotas.get((provider, "5h"))
    if five is not None and five.used_pct is not None and five.used_pct >= FIVE_HOUR_FULL_PCT:
        return False, f"5 小時額度已用 {five.used_pct:g}%"
    if five is None or five.used_pct is None:
        why += "；5 小時額度不明"
    return True, why


def choose(
    task_type: str,
    quotas: dict,
    cfg: RouterConfig | None = None,
    author: str | None = None,
    private: bool = False,
) -> Decision:
    """Pick a provider for one task. ``author`` (required for reviews) is never picked."""
    cfg = cfg or RouterConfig()
    if task_type not in cfg.routes:
        raise ValueError(f"unknown task type {task_type!r}; known: {sorted(cfg.routes)}")
    if task_type == "review" and not author:
        raise ValueError("a review needs the author's provider, so it can be skipped")
    author = normalize(author) if author else None
    private = private or task_type == "private"
    skipped: dict[str, str] = {}
    order = list(cfg.routes[task_type])
    if private:
        order += [p for p in cfg.routes.get("private", []) if p not in order]
    for provider in order:
        if private and provider not in NO_QUOTA:
            skipped[provider] = "私密資料不出筆電"
            continue
        if author and provider == author:
            skipped[provider] = "審查者必須和作者不同"
            continue
        ok, why = _check(provider, quotas, cfg.rule(provider))
        if ok:
            return Decision(
                task_type, provider, why, skipped, cfg.rule(provider).notify_each_dispatch
            )
        skipped[provider] = why
    return Decision(task_type, None, "沒有可用的提供者", skipped)


def route(
    task_type: str,
    ledger: Path,
    now: datetime,
    cfg: RouterConfig | None = None,
    author: str | None = None,
    private: bool = False,
) -> Decision:
    cfg = cfg or RouterConfig()
    quotas = latest_quota(usage._rows(ledger), now, cfg.stale_hours)
    return choose(task_type, quotas, cfg, author, private)
