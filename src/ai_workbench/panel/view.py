"""What the phone panel shows, read from the records the platform already keeps.

Reads only. Each part is read on its own: one broken file is reported as unreadable
(``ok: false``) and the other parts still show. Quota follows the router's rules
(``dispatch.latest_quota``): every number carries ``valid_until``, and the page stops
showing it as current at that moment, even when the page is an old saved copy.
"""

from __future__ import annotations

import json
import ntpath
import posixpath
import re
import sys
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from ai_workbench import vendors
from ai_workbench.doctor.system import RealSystem
from ai_workbench.panel import characters, facts, pins
from ai_workbench.router import attribution, dispatch, usage
from ai_workbench.secretary import outside, persona, sources
from ai_workbench.secretary.commitments import MAX_DECIDED, OPS, CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import DecisionStore
from ai_workbench.secretary.work import Snapshot, WorkStore

VERSION = 1  # of the snapshot's shape; a phone drops a saved copy of another version
MAX_ITEMS = 30
MAX_STORY = 40
MAX_TEXT = 400
# A full path inside other text: a drive, a network share, home, file:, or a usual Unix root
# (also Git Bash's /d/) that does not continue a word, so 草稿/PR and web addresses pass.
_PATH = re.compile(
    r"(?<![A-Za-z])[A-Za-z]:[\\/]|\\\\|~[\\/]|file:"
    r"|(?<![A-Za-z0-9._/-])/(?:home|Users|mnt|media|root|tmp|var|opt|srv|[A-Za-z])/",
    re.I,
)
WINDOW_ORDER = ("5h", "daily", "weekly", "monthly")


def _clip(text: object) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= MAX_TEXT else flat[: MAX_TEXT - 1] + "…"


def _there(path: str | Path) -> Path:
    """``path``, if its folder exists. A file not written yet is empty; a missing folder
    is a wrong setting, and must not read as "nothing to do"."""
    path = Path(path)
    if not path.parent.is_dir():
        raise FileNotFoundError("folder")
    return path


def _part(read: Callable[[], tuple[bool, list[dict]]], most: int = MAX_ITEMS) -> dict:
    """One part of the page. ``ok`` is False when something in it may be missing."""
    try:
        ok, items = read()
    except Exception as exc:  # noqa: BLE001 - one broken record must not blank the page
        # The kind of error goes to the console; the page only says it cannot be read.
        print(f"panel: a part is unreadable: {type(exc).__name__}", file=sys.stderr, flush=True)
        ok, items = False, []
    return {"ok": ok, "items": items[:most], "more": max(0, len(items) - most)}


# --- quota ------------------------------------------------------------------------------


def _last_number(rows: list[dict], provider: str, window: str, now: datetime) -> tuple:
    """(used, when, its reset) of the last number read in the window still running."""
    for r in reversed(attribution._readings(rows, provider, window)):
        if r.reset_at is not None and r.reset_at <= now:
            break  # it belongs to a window that is over
        if r.t <= now:
            return r.used, r.t.isoformat(), r.reset_at.isoformat() if r.reset_at else ""
    return None, "", ""


def _split(
    rows: list[dict], log: attribution.Log, provider: str, now: datetime, shown: float | None
) -> dict | None:
    """Who used the week, only when it splits the same number the page shows."""
    sp = attribution.subscription_split(rows, log, provider, "weekly", now)
    if shown is None or sp.total != shown or not (sp.exact or log.coverage):
        return None
    parts = {k: round(getattr(sp, k), 1) for k in ("owner", "platform", "unknown")}
    return {**parts, "exact": sp.exact}


def _quota(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    rows = usage._rows(_there(cfg.quota_file))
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
            full = ""  # unknown, but one of the readings in doubt says it is used up
            if q.used_up:
                full = (q.reset_at or now + timedelta(hours=usage.STALE_HOURS)).isoformat()
            last, last_at, last_reset = _last_number(rows, v.id, name, now)
            windows.append(
                {
                    "window": name,
                    "used": q.used_pct,
                    "valid_until": until,
                    "low": q.used_pct is not None and q.used_pct >= line,
                    "reset_at": q.reset_at.isoformat() if q.reset_at else "",
                    "last_used": last,
                    "last_at": last_at,
                    "last_reset": last_reset,
                    "maybe_full_until": full,
                }
            )
        weekly = next((w["used"] for w in windows if w["window"] == "weekly"), None)
        out.append(
            {
                "id": v.id,
                "name": v.short.split("（")[0],
                "windows": windows,
                "split": _split(rows, log, v.id, now, weekly),
            }
        )
    return True, out


# --- what needs the owner, and what is going on -----------------------------------------


def _clean(snap: Snapshot) -> bool:
    return not (snap.broken or snap.orphans)


def _needs(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    # Shown whether or not [prep] is on: ``secretary decide add`` works either way.
    store = DecisionStore(_there(cfg.decisions_file))
    found = store.all().values()
    ok = store._broken == 0  # from the same read, so a line being written is not missed
    out = [
        {
            "kind": "decision",
            "id": d.id,
            "text": _clip(d.question),
            "options": [_clip(o) for o in d.options],
            "recommend": d.recommend,
            "untrusted": d.untrusted,
            "card": d.card,
        }
        for d in found
        if d.status == "open"
    ]
    try:
        snap = WorkStore(_there(cfg.work_file)).snapshot()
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
                    "where": _where(t.where),
                    "checks": checks,
                }
            )
    return ok and _clean(snap), out


def _where(text: str) -> str:
    """Where a result is, without the laptop's folders: a file by its name, a web address
    whole, other words as they are. Words with a full path inside are not taken apart (a
    path may hold spaces, so where it ends is a guess): they become "on the laptop"."""
    if (ntpath.isabs(text) or posixpath.isabs(text)) and "://" not in text:
        return _clip(PureWindowsPath(text).name)  # splits on both kinds of slash
    if _PATH.search(text) or posixpath.isabs(text):
        return "筆電上"
    if len(text.split()) == 1 and _web(text):
        return text  # not clipped: half an address opens nothing
    return _clip(text)


def _work(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    snap = WorkStore(_there(cfg.work_file)).snapshot()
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
    store = CommitmentStore(_there(cfg.commitments_file))
    known = all(ev.get("op") in OPS for ev in store._events())
    return known, [
        {
            "id": c.id,
            "text": _clip(c.text),
            "due": c.due,
            "platform": c.owner == "platform",
            "key": c.key,
            "space": c.space,
            "decided": c.decided[-MAX_DECIDED:],
            "now": c.now,
            "next": c.next,
            "turn": c.turn,
        }
        for c in store.open()
    ]


def _outside(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    fresh, rows = outside.read(cfg, now)
    return fresh, [r | {"text": _clip(r["text"]), "url": _web(r["url"])} for r in rows]


def _spaces(cfg: SecretaryConfig) -> tuple[bool, list[dict]]:
    spaces = CommitmentStore(_there(cfg.commitments_file)).spaces().values()
    return True, [{"id": s.id, "name": s.name} for s in spaces if s.status == "open"]


def _platform(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    folder = Path(cfg.incident_dir)
    if not cfg.incident_dir or not folder.parent.is_dir():
        return False, []
    if not folder.is_dir():  # doctor makes it with the first incident; or it is a typo
        return True, [{"text": "還沒有故障紀錄"}]
    dated = True  # sources.platform skips an incident whose time it cannot read
    for path in sorted(folder.glob("*.jsonl"))[-2:]:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                dated &= _aware(json.loads(line).get("started_at"))
    found = sources.platform(RealSystem(), cfg, now)
    return dated, [{"text": _clip(i.title.removeprefix("[平台] "))} for i in found]


def card(cfg: SecretaryConfig, cid: str) -> dict | None:
    """What its page on the phone needs beyond the list: how it went, and every decision."""
    store = CommitmentStore(_there(cfg.commitments_file))
    items, spaces = store.all(), store.spaces()
    if (c := items.get(cid)) is None:
        return None
    return {
        "id": c.id,
        "text": _clip(c.text),
        "due": c.due,
        "platform": c.owner == "platform",
        "space": c.space if c.space in spaces else "",
        "status": c.status,
        "decided": c.decided,
        "now": c.now,
        "next": c.next,
        "turn": c.turn,
        "story": store.story(cid)[-MAX_STORY:],
    }


def _aware(text: object) -> bool:
    try:
        return datetime.fromisoformat(str(text)).tzinfo is not None
    except ValueError:
        return False


def _web(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    return url if parts.scheme in ("https", "http") and parts.netloc else ""


def snapshot(cfg: SecretaryConfig, now: datetime) -> dict:
    who = persona.from_config(cfg)
    return {
        "version": VERSION,
        "at": now.isoformat(),
        "chief": who.chief,
        "owner": who.owner,
        "chat_url": _web(cfg.ntfy_click),
        "chat": cfg.panel_chat,
        "cards": cfg.panel_chat and cfg.panel_cards,
        "facts": facts.offered(cfg),
        "private": cfg.panel_chat and cfg.panel_private != "off",
        "voice": cfg.panel_chat and cfg.panel_voice,
        "speaker": cfg.panel_chat and bool(cfg.panel_speaker or cfg.panel_characters),
        "microsoft": cfg.panel_chat and cfg.panel_speaker == "microsoft",
        "characters": characters.names(cfg) if cfg.panel_chat else {},
        "voice_credit": characters.credit(cfg) if cfg.panel_chat else "",
        "needs": _part(lambda: _needs(cfg)),
        "quota": _part(lambda: _quota(cfg, now)),
        "work": _part(lambda: _work(cfg)),
        "promises": _part(lambda: _promises(cfg)),
        "outside": _part(lambda: _outside(cfg, now), outside.MOST),
        "spaces": _part(lambda: _spaces(cfg)),
        "pins": _part(lambda: (True, pins.shown(cfg) if cfg.panel_chat else [])),
        "platform": _part(lambda: _platform(cfg, now)),
    }
