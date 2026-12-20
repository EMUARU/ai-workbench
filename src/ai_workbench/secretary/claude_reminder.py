"""Tell the owner in time that the Claude Code sign-in is about to end.

Renewal keeps the sign-in alive for about a month; then Anthropic wants a person
to approve it again, and no renewal extends that. Claude Code gives the end as a
range of three days, so the reminder counts to the early side of it. At most one
push a day, never in quiet hours, and nothing before a sign-in was ever seen.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from ai_workbench.secretary import claude_login

EARLY_END = timedelta(days=3)  # `claude auth status --text`: "between <end - 3 d> and <end>"
REMIND_BEFORE = timedelta(days=3)
_sent: dict[Path, str] = {}  # also in memory: an unwritable state file must not repeat a push
HOW = "在筆電桌面點兩下「重新登入 AI」選 Claude，瀏覽器按同意就好"


def sign_in_end(path: Path) -> float | None:
    """When the sign-in itself ends (epoch seconds); None when Claude Code did not say."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))["claudeAiOauth"][
            "refreshTokenExpiresAt"
        ]
        return None if isinstance(value, bool) else float(value) / 1000
    except Exception:  # noqa: BLE001 - missing or odd data only means "unknown"
        return None


def title(path: Path, now: datetime) -> str | None:
    """The push title that is due at ``now`` (with the owner's time zone), or None."""
    expiry = claude_login.read_expiry(path)
    if expiry == claude_login.UNREADABLE:
        return None
    if expiry == claude_login.SIGNED_OUT:
        return "Claude 登入已失效，平台讀不到 Claude 額度"
    end = sign_in_end(path)
    if end is None:
        return None
    try:
        early = datetime.fromtimestamp(end, now.tzinfo) - EARLY_END
    except (OverflowError, OSError, ValueError):
        return None
    days = (early.date() - now.date()).days  # whole days, so quiet hours cannot eat one
    if days > REMIND_BEFORE.days:
        return None
    if days <= 0:
        return "Claude 登入隨時會到期"
    return f"Claude 登入最快 {early.month}/{early.day} 到期（{days} 天後）"


def remind(
    state: Path, now: datetime, send: Callable[[str, str], bool] | None, path: Path | None = None
) -> bool:
    """Push once a day while something is due. A failed push is tried again next round.

    ``send`` is None in quiet hours: the sign-in is still noted, nothing is pushed.
    """
    path = path or claude_login.credentials_path()
    try:
        saved = json.loads(state.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    seen = isinstance(claude_login.read_expiry(path), float)
    text = title(path, now)
    today = now.date().isoformat()
    sent = False
    done = today in (saved.get("sent_on"), _sent.get(state))
    if send and text and (seen or saved.get("seen")) and not done:
        sent = send(text, HOW)
        if sent:
            _sent[state] = today
    new = {
        "seen": bool(seen or saved.get("seen")),
        "sent_on": today if sent else saved.get("sent_on", ""),
    }
    if new != saved:
        state.parent.mkdir(parents=True, exist_ok=True)
        tmp = state.with_suffix(".tmp")
        tmp.write_text(json.dumps(new), encoding="utf-8")
        os.replace(tmp, state)
    return sent
