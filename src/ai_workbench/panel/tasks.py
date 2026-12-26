"""The owner's own list, changed from the phone (ADR 0026).

Only ``commitments.jsonl`` is written, by the same store the chief uses. Nothing here calls
a model. Every change says how things are to be, not what to flip, so the same request twice
(a phone that did not hear the answer) ends the same; adding carries the tap's own key.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path

from ai_workbench.panel.chat import ChatError
from ai_workbench.secretary import cards
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

MAX_TEXT = 300
WAIT_S = 4.0  # for the chief to finish writing; the page gives up after 10
FAR = timedelta(days=3 * 366)
_ID = re.compile(r"C[0-9]{4}-[0-9]{1,6}")
_KEY = re.compile(r"[0-9a-f]{32}")


def _due(raw: object, now: datetime) -> str:
    if raw == "":
        return ""  # no due time
    try:
        due = datetime.fromisoformat(raw) if isinstance(raw, str) else None
        if due is None or due.tzinfo is None or abs(due - now) > FAR:
            raise ValueError
    except (ValueError, OverflowError):
        raise ChatError("bad") from None
    return due.astimezone(now.tzinfo).isoformat(timespec="minutes")


def change(cfg: SecretaryConfig, body: object, now: datetime) -> dict:
    """One change to the list. Raises ChatError with the reason; gives the entry's id."""
    if not isinstance(body, dict):
        raise ChatError("bad")
    path = Path(cfg.commitments_file)
    if not path.parent.is_dir():  # a wrong setting: do not start a second list there
        raise FileNotFoundError("folder")
    store = CommitmentStore(path, WAIT_S)
    op, cid = body.get("op"), body.get("id")
    if op == "add":
        text, key = body.get("text"), body.get("key")
        if not isinstance(text, str) or not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ChatError("bad")
        text = " ".join(text.split())
        if not text or any("\ud800" <= c <= "\udfff" for c in text):
            raise ChatError("bad")
        if len(text) > MAX_TEXT:
            raise ChatError("long")
        due, space = _due(body.get("due", ""), now), body.get("space", "")
        if not isinstance(space, str):
            raise ChatError("bad")
        try:
            return {"id": store.add(text, now, due, "me", "小窗", key, space).id}
        except KeyError:
            raise ChatError("gone") from None  # the project was closed meanwhile
    if not isinstance(cid, str) or not _ID.fullmatch(cid):
        raise ChatError("bad")
    try:
        if op == "done":
            store.done(cid, now)
        elif op == "drop":
            store.drop(cid, now)
        elif op == "reopen":
            store.reopen(cid, now)
        elif op == "due":
            due = _due(body.get("due"), now)
            if cid in (known := store.all()) and known[cid].status != "open":
                raise ChatError("gone")  # the chief closed it meanwhile
            store.snooze(cid, due)
        else:
            raise ChatError("bad")
    except KeyError:
        raise ChatError("gone") from None
    cards.refresh(cfg)
    return {"id": cid}
