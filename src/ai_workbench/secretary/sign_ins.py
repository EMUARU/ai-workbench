"""Notice when the ChatGPT, Codex or Muse sign-in stops working, and say so once a day.

These vendors give no end date, so there is nothing to count down to: OpenClaw and
Codex renew their own sign-in, Muse does not say how long one lasts. What can be
seen is a check that used to work and now fails several times in a row. One
failure is never enough (network, restart), and a provider that never worked here
is never reported. Claude has an end date; see ``claude_reminder``.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ai_workbench.doctor.system import System

OK, FAILED, UNKNOWN = "ok", "failed", "unknown"
FAILS_NEEDED = 3  # hourly checks
NAMES = {"chatgpt": "ChatGPT（OpenClaw）", "codex": "Codex", "muse": "Muse"}
HOW = "在筆電桌面點兩下「重新登入 AI」，選要登入的那一家"
_sent: dict[tuple[Path, str], str] = {}  # an unwritable state file must not repeat a push


def codex_status(system: System) -> str:
    """``codex login status`` reads the saved sign-in only: no network, no model."""
    codex = shutil.which("codex")
    if not codex:
        return UNKNOWN
    try:
        res = system.run([codex, "login", "status"], 30)
    except OSError:
        return UNKNOWN
    text = (res.out + res.err).lower()
    if res.rc == 0 and "logged in" in text and "not logged in" not in text:
        return OK
    return FAILED if "not logged in" in text else UNKNOWN


def muse_status(why: str) -> str:
    """From the reason ``muse usage`` gave; only a rejected credential means signed out."""
    if "credential_rejected" in why:
        return FAILED
    return OK if why.startswith("muse usage 成功") else UNKNOWN


def _load(state: Path) -> dict:
    try:
        data = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if k in NAMES and isinstance(v, dict)}


def _save(state: Path, data: dict) -> None:
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    os.replace(tmp, state)


def record(state: Path, results: dict[str, str]) -> None:
    """Keep one round of checks. UNKNOWN changes nothing."""
    data = _load(state)
    for name, result in results.items():
        row = data.setdefault(name, {})
        if result == OK:
            row.update(seen=True, fails=0)
        elif result == FAILED:
            fails = row.get("fails")
            row["fails"] = min((fails if isinstance(fails, int) else 0) + 1, 1000)
    _save(state, data)


def remind(state: Path, now: datetime, send: Callable[[str, str], bool]) -> list[str]:
    """Push at most once a day for each sign-in that stopped working.

    Those due together share one push; one that breaks later is told the same day.
    """
    data, today = _load(state), now.date().isoformat()
    due = [
        name
        for name, row in data.items()
        if row.get("seen")
        and isinstance(row.get("fails"), int)
        and row["fails"] >= FAILS_NEEDED
        and today not in (row.get("sent_on"), _sent.get((state, name)))
    ]
    if not due:
        return []
    if not send("可能要重新登入：" + "、".join(NAMES[n] for n in due), HOW):
        return []
    for name in due:
        _sent[(state, name)] = today
        data[name]["sent_on"] = today
    _save(state, data)
    return due
