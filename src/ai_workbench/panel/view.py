"""What the phone panel shows, read from the records the platform already keeps.

Reads only. Each part is read on its own: one broken file is reported as unreadable
(``ok: false``) and the other parts still show. Quota follows the router's rules
(``dispatch.latest_quota``): every number carries ``valid_until``, and the page stops
showing it as current at that moment, even when the page is an old saved copy.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from urllib.parse import urlsplit

from ai_workbench import vendors
from ai_workbench.doctor.system import RealSystem
from ai_workbench.router import attribution, dispatch, usage
from ai_workbench.secretary import persona, sources
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import DecisionStore
from ai_workbench.secretary.work import Snapshot, WorkStore

MAX_ITEMS = 30
MAX_TEXT = 400
WINDOW_ORDER = ("5h", "daily", "weekly", "monthly")


def _clip(text: object) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= MAX_TEXT else flat[: MAX_TEXT - 1] + "…"


def _part(read: Callable[[], tuple[bool, list[dict]]]) -> dict:
    """One part of the page. ``ok`` is False when something in it may be missing."""
    try:
        ok, items = read()
    except Exception as exc:  # noqa: BLE001 - one broken record must not blank the page
        # The kind of error goes to the console; the page only says it cannot be read.
        print(f"panel: a part is unreadable: {type(exc).__name__}", file=sys.stderr, flush=True)
        ok, items = False, []
    return {"ok": ok, "items": items[:MAX_ITEMS], "more": max(0, len(items) - MAX_ITEMS)}


# --- quota ------------------------------------------------------------------------------


def _last_number(rows: list[dict], provider: str, window: str, now: datetime) -> tuple:
    """(used, when) of the last number read in the window that is still running."""
    for r in reversed(attribution._readings(rows, provider, window)):
        if r.reset_at is not None and r.reset_at <= now:
            break  # it belongs to a window that is over
        if r.t <= now:
            return r.used, r.t.isoformat()
    return None, ""


def _split(rows: list[dict], log: attribution.Log, provider: str, now: datetime) -> dict | None:
    sp = attribution.subscription_split(rows, log, provider, "weekly", now)
    if sp.total is None or not (sp.exact or log.coverage):
        return None
    parts = {k: round(getattr(sp, k), 1) for k in ("owner", "platform", "unknown")}
    return {**parts, "exact": sp.exact}


def _quota(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    rows = usage._rows(cfg.quota_file)
    log = attribution.load_log(cfg.quota_file.with_name(attribution.ACTIVITY_FILE))
    latest = dispatch.latest_quota(rows, now, usage.STALE_HOURS)
    out = []
    for v in vendors.enabled(vendors.resolve(cfg.vendors)):
        if not v.quota:
            continue
        names = {w for p, w in latest if p == v.id} & set(WINDOW_ORDER)
        names |= set(v.windows or vendors.DEFAULT_WINDOWS)
        line = min(cfg.quota_stop.get(v.id, 100.0), cfg.quota_warn_pct)
        windows = []
        for name in sorted(names, key=WINDOW_ORDER.index):
            q = latest.get((v.id, name), dispatch.Quota(None, "帳本沒有讀數"))
            until = ""
            if q.used_pct is not None and q.read_at is not None:
                ends = q.read_at + timedelta(hours=usage.STALE_HOURS)
                until = min(ends, q.reset_at or ends).isoformat()
            last, last_at = _last_number(rows, v.id, name, now)
            windows.append(
                {
                    "window": name,
                    "used": q.used_pct,
                    "valid_until": until,
                    "low": q.used_pct is not None and q.used_pct >= line,
                    "reset_at": q.reset_at.isoformat() if q.reset_at else "",
                    "last_used": last,
                    "last_at": last_at,
                }
            )
        weekly_known = any(w["window"] == "weekly" and w["used"] is not None for w in windows)
        out.append(
            {
                "id": v.id,
                "name": v.short.split("（")[0],
                "windows": windows,
                "split": _split(rows, log, v.id, now) if weekly_known else None,
            }
        )
    return True, out


# --- what needs the owner, and what is going on -----------------------------------------


def _clean(snap: Snapshot) -> bool:
    return not (snap.broken or snap.orphans)


def _needs(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    ok, out = True, []
    if cfg.prep_enabled:
        store = DecisionStore(cfg.decisions_file)
        for d in store.open():
            out.append(
                {
                    "kind": "decision",
                    "id": d.id,
                    "text": _clip(d.question),
                    "options": [_clip(o) for o in d.options],
                    "recommend": d.recommend,
                    "untrusted": d.untrusted,
                }
            )
        ok = store.broken() == 0
    try:
        snap = WorkStore(cfg.work_file).snapshot()
    except Exception as exc:  # noqa: BLE001 - still show the decisions that were read
        print(f"panel: work log unreadable: {type(exc).__name__}", file=sys.stderr, flush=True)
        return False, out
    for t in snap.tasks.values():
        if t.problems:
            out.append({"kind": "problem", "id": t.id, "text": _clip(t.goal)})
        elif t.state == "delivered":
            # Counts only: a check's command can hold paths or tokens.
            checks = len(t.evidence[-1]["checks"]) if t.evidence else 0
            out.append(
                {
                    "kind": "accept",
                    "id": t.id,
                    "text": _clip(t.goal),
                    "where": _clip(t.where),
                    "checks": checks,
                }
            )
    return ok and _clean(snap), out


def _work(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    snap = WorkStore(cfg.work_file).snapshot()
    going = [
        {
            "id": t.id,
            "text": _clip(t.goal),
            "state": t.state,
            "who": _clip(t.executor),
            "returns": t.returns,
            "since": t.history[-1]["at"] if t.history else "",
        }
        for t in snap.tasks.values()
        if not t.problems and t.state in ("new", "running", "executed", "verified")
    ]
    order = ("verified", "executed", "running", "new")
    return _clean(snap), sorted(going, key=lambda w: order.index(w["state"]))


def _promises(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    return True, [
        {"id": c.id, "text": _clip(c.text), "due": c.due, "platform": c.owner == "platform"}
        for c in CommitmentStore(cfg.commitments_file).open()
    ]


def _platform(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    found = sources.platform(RealSystem(), cfg, now)
    return True, [{"text": _clip(i.title.removeprefix("[平台] "))} for i in found]


def _web(url: str) -> str:
    parts = urlsplit(url)
    return url if parts.scheme in ("https", "http") and parts.netloc else ""


def snapshot(cfg: SecretaryConfig, now: datetime) -> dict:
    who = persona.from_config(cfg)
    return {
        "at": now.isoformat(),
        "chief": who.chief,
        "owner": who.owner,
        "chat_url": _web(cfg.ntfy_click),
        "needs": _part(lambda: _needs(cfg)),
        "quota": _part(lambda: _quota(cfg, now)),
        "work": _part(lambda: _work(cfg)),
        "promises": _part(lambda: _promises(cfg)),
        "platform": _part(lambda: _platform(cfg, now)),
    }
