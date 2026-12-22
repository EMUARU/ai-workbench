"""Route hints: which model the next chat turns should use (docs/router-per-turn.md, #88).

    python -m ai_workbench.router.hints --ledger quota-daily.csv --config router.toml \\
        --out route-hints.json

The router writes this small file after every quota reading; the OpenClaw plugin
``plugins/per-turn-router`` reads it on each turn. All judgement stays here, so the
plugin never starts Python, reads the ledger or sees a credential.

Rules, on top of ``dispatch.choose``:

- Off unless ``[per_turn] enabled = true``. Only accounts named in ``[per_turn.models]``
  are used, and only subscriptions: a chat turn can never reach a paid API or the lane.
- An unknown or stale weekly reading never changes the model (ADR 0003).
- First choice is an account under the platform's own line. When none is, the owner's
  chat may use the reserve, which is kept for exactly that; hard limits always hold.
  ``auto_dispatch`` is about background work, so it does not matter here.
- A hint ends when anything it was based on may have changed: the reading gets stale, or
  a window of a listed account resets. After that the chat uses its normal model.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import tomllib
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.router import usage
from ai_workbench.router.dispatch import (
    NO_QUOTA,
    SHORT_NAMES,
    Context,
    RouterConfig,
    _flag,
    build_context,
    choose,
    lane_from_text,
    latest_quota,
    load_config,
    normalize,
)

VERSION = 1
DEFAULT_AGENTS = {"main": "chat", "private": "private"}


@dataclass(frozen=True)
class PerTurn:
    enabled: bool = False
    models: dict[str, str] = field(default_factory=dict)  # account id -> "provider/model"
    agents: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_AGENTS))  # -> task type


@dataclass(frozen=True)
class Hint:
    account: str
    model: str  # "provider/model" as OpenClaw names it
    valid_until: datetime
    reason: str


def _table(raw: dict, key: str) -> dict[str, str]:
    value = raw.get(key, {})
    if not isinstance(value, dict) or not all(isinstance(v, str) for v in value.values()):
        raise ValueError(f"[per_turn.{key}] must be a table of strings")
    return value


def load_per_turn(path: Path, cfg: RouterConfig) -> PerTurn:
    """``[per_turn]`` from router.toml. A mistake is an error, never a guess."""
    text = path.read_text(encoding="utf-8-sig")
    raw = tomllib.loads(text).get("per_turn", {})
    if not isinstance(raw, dict):
        raise ValueError("[per_turn] must be a table")
    unknown = set(raw) - {"enabled", "models", "agents"}
    if unknown:
        raise ValueError(f"[per_turn] unknown setting: {', '.join(sorted(unknown))}")
    lane = lane_from_text(text).provider
    models = {}
    for name, ref in _table(raw, "models").items():
        account = normalize(name)
        rule = cfg.providers.get(account)
        if rule is None or rule.kind != "subscription" or account in NO_QUOTA or account == lane:
            raise ValueError(f"[per_turn.models] {name} is not a subscription account")
        provider, _, model = ref.strip().partition("/")
        if not provider or not model:
            raise ValueError(f"[per_turn.models] {name} must be provider/model, got {ref!r}")
        models[account] = f"{provider}/{model}"
    agents = _table(raw, "agents") or DEFAULT_AGENTS
    for agent, task in agents.items():
        if task not in cfg.routes or task == "review":
            raise ValueError(f"[per_turn.agents] {agent}: {task!r} cannot be used for chat")
    return PerTurn(_flag("per_turn", raw, "enabled", False), models, dict(agents))


def pick(
    task: str, quotas: dict, cfg: RouterConfig, per_turn: PerTurn, ctx: Context
) -> Hint | None:
    """The account for this kind of chat, or None to leave the model alone."""
    now = ctx.now or datetime.now(UTC)
    # Unknown never routes, not even in the second pass, where ``direct`` would allow it.
    known = {
        name
        for name in per_turn.models
        if (week := quotas.get((name, "weekly"))) and week.used_pct is not None and week.read_at
    }
    chat = replace(
        cfg,
        routes={t: [p for p in order if p in known] for t, order in cfg.routes.items()},
        providers={
            name: replace(rule, auto_dispatch=True) if name in known else rule
            for name, rule in cfg.providers.items()
        },
    )
    decision = choose(task, quotas, chat, ctx=ctx)
    if decision.provider is None:
        decision = choose(task, quotas, chat, ctx=ctx, direct=True)
    account = decision.provider
    if account is None:
        return None
    # min(..., now): a reading dated in the future must not stretch the hint.
    read_at = min(quotas[(account, "weekly")].read_at, now)
    ends = [read_at + timedelta(hours=cfg.stale_hours)]
    ends += [
        quota.reset_at
        for (name, _window), quota in quotas.items()
        if name in per_turn.models and quota.reset_at is not None and quota.reset_at > now
    ]
    return Hint(account, per_turn.models[account], min(ends), decision.reason)


def _iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _write(path: Path, hints: dict[str, Hint], now: datetime) -> None:
    agents = {}
    for agent, hint in hints.items():
        provider, _, model = hint.model.partition("/")
        agents[agent] = {
            "account": hint.account,
            "provider": provider,
            "model": model,
            "valid_until": _iso(hint.valid_until),
        }
    data = {"version": VERSION, "generated_at": _iso(now), "agents": agents}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for attempt in range(5):  # Windows refuses the swap while a turn is reading the file
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    finally:
        tmp.unlink(missing_ok=True)


def refresh(ledger: Path, config: Path, out: Path, now: datetime, tz: str = "Asia/Taipei") -> str:
    """Rewrite the hints file from the ledger as it is now. Returns one line for the owner.

    Broken settings write an empty file: the chat goes back to its normal model at once
    instead of following the last good hint. Only a failing write raises (``OSError``).
    """
    hints: dict[str, Hint] = {}
    try:
        cfg = load_config(config)
        per_turn = load_per_turn(config, cfg)
        if not per_turn.enabled:
            note = "聊天自動選模型：關閉"
        else:
            quotas = latest_quota(usage._rows(ledger), now, cfg.stale_hours)
            ctx = build_context(ledger, now, cfg, tz)
            parts = []
            for agent, task in per_turn.agents.items():
                hint = pick(task, quotas, cfg, per_turn, ctx)
                if hint is None:
                    parts.append(f"{agent} 用原本的模型")
                    continue
                hints[agent] = hint
                name = SHORT_NAMES.get(hint.account, hint.account)
                parts.append(f"{agent} 用 {name}（{hint.reason}）")
            note = "聊天自動選模型：" + "，".join(parts)
    except (ValueError, OSError) as exc:
        hints = {}
        note = f"聊天自動選模型：設定讀不懂，先用原本的模型（{type(exc).__name__}）"
    _write(out, hints, now)
    return note


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.router.hints")
    p.add_argument("--ledger", required=True)
    p.add_argument("--config", required=True, help="router.toml with a [per_turn] section")
    p.add_argument("--out", required=True, help="route-hints.json the OpenClaw plugin reads")
    p.add_argument("--tz", default="Asia/Taipei")
    a = p.parse_args(argv)
    print(refresh(Path(a.ledger), Path(a.config), Path(a.out), datetime.now(UTC), a.tz))
    return 0


if __name__ == "__main__":
    sys.exit(main())
