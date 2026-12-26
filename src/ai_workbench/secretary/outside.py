"""What the last check found outside the platform's own records (#157).

Tasks, decisions and work have records of their own, and the phone panel reads those. What
GitHub, mail and the calendar say was only ever told in a report. Each check-in writes it
here, so the panel can list it without asking anybody and without a model.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.model import Item, Urgency

FILE = "outside.json"
SOURCES = ("github", "calendar", "mail", "quota", "prep", "secretary", "platform")
MOST = 200


def _shown(item: Item) -> bool:
    """Whether the panel has no other place for it, and it is worth a line there."""
    if item.source == "platform":
        return item.key == "backup"  # trouble of the platform itself is under the list
    if item.source == "mail":
        return item.urgency >= Urgency.NORMAL  # the rest can be read in the mailbox
    return item.source in SOURCES


def _row_id(item: Item) -> str:
    """Another trouble under the same key, or an appointment moved, is a new row. An
    appointment's words count down the minutes, so its time stands for them."""
    says = item.when if item.source == "calendar" else item.title
    raw = f"{item.fingerprint}|{says}".encode("utf-8", "replace")
    return hashlib.sha256(raw).hexdigest()[:16]


def _plain(text: str) -> str:
    """Half a character from a broken mail must not stop the check."""
    return text.encode("utf-8", "replace").decode("utf-8")


def write(cfg: SecretaryConfig, items: list[Item], now: datetime) -> None:
    rows = sorted(filter(_shown, items), key=lambda i: (-i.urgency, i.when or "~"))
    rows = [
        {
            "id": _row_id(i),
            "source": i.source,
            "text": _plain(i.title),
            "urgency": int(i.urgency),
            "url": _plain(i.url),
            "when": _plain(i.when),
        }
        for i in rows[:MOST]
    ]
    path = Path(cfg.state_dir) / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{FILE}.{os.getpid()}.tmp")
    data = {"at": now.isoformat(timespec="seconds"), "items": rows}
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def read(cfg: SecretaryConfig, now: datetime) -> tuple[bool, list[dict]]:
    """(whether it is recent, the rows). No file: no check has run yet, which is not
    the same as nothing to tell."""
    path = Path(cfg.state_dir) / FILE
    if not path.exists():
        return False, []
    data = json.loads(path.read_text(encoding="utf-8"))
    late = timedelta(minutes=max(60.0, 3 * cfg.interval_min))
    return now - datetime.fromisoformat(data["at"]) <= late, data["items"]
