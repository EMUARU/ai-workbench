"""Which conversation belongs to which card (ADR 0027).

The owner sees one chat; behind it a card has an OpenClaw session of its own, so a turn
about it does not carry everything else that was ever said. ``cards.json``, next to the
owner's list, names those sessions for the plugins that run inside OpenClaw: the page to
start from, the title and the space. It is written right before a message goes out
(``note``) and after every change of the list (``refresh``), so also a turn that waited
starts from the page as it is then.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from ai_workbench import filelock
from ai_workbench.secretary.commitments import CommitmentStore, page
from ai_workbench.secretary.config import SecretaryConfig

ID = re.compile(r"C[0-9]{4}-[0-9]{1,6}")
SHOWN = 12  # cards whose talk is in the chat, the last ones talked about
KEPT = 300
WAIT_S = 4.0
EVERYDAY = "日常"  # the space of a card that belongs to no project


def file(cfg: SecretaryConfig) -> Path:
    return Path(cfg.commitments_file).with_name("cards.json")


def key(cfg: SecretaryConfig, card: str) -> str:
    """The card's session, with the agent of the owner's own chat."""
    if not card:
        return cfg.panel_chat_session
    agent = cfg.panel_chat_session.split(":")[1]
    return f"agent:{agent}:card-{card.lower()}"


def _read(path: Path) -> dict[str, dict]:
    """Missing or damaged is empty. A file that is there and cannot be read now raises: taken
    as empty, the next write would drop every other card."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in found.items() if ID.fullmatch(v["card"]) and v["talked"]}
    except (FileNotFoundError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def talked(cfg: SecretaryConfig) -> list[str]:
    """The cards that were talked about, the last one first."""
    try:
        rows = _read(file(cfg)).values()
    except OSError:
        return []  # asked again a moment later
    return [v["card"] for v in sorted(rows, key=lambda v: str(v["talked"]), reverse=True)[:SHOWN]]


def _replace(tmp: Path, path: Path) -> None:
    for attempt in range(5):
        try:
            return os.replace(tmp, path)
        except PermissionError:  # Windows: a phone or the plugin is reading it right now
            if attempt == 4:
                raise
            time.sleep(0.05)


def _write(cfg: SecretaryConfig, card: str = "", now: datetime | None = None) -> bool:
    """Every known card's page as the list has it now, and ``card`` as just talked about.
    False when ``card`` is not on the list."""
    path = file(cfg)
    store = CommitmentStore(cfg.commitments_file, WAIT_S)
    with filelock.locked(path, WAIT_S):  # always this one first, then the list's own
        rows = _read(path)
        if not rows and not card:
            return True
        items, spaces = store.read()
        if card and card not in items:
            return False
        if card:
            rows[key(cfg, card)] = {"card": card, "talked": now.isoformat(timespec="seconds")}
        newest = sorted(rows.items(), key=lambda kv: str(kv[1]["talked"]))[-KEPT:]
        out = {}
        for session, row in newest:
            if (c := items.get(row["card"])) is None:
                continue
            space = spaces[c.space].name if c.space in spaces else ""
            out[session] = {
                "card": c.id, "title": c.text, "space": space or EVERYDAY,
                "page": page(c, space), "talked": row["talked"],
            }  # fmt: skip
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        _replace(tmp, path)
    return True


def note(cfg: SecretaryConfig, card: str, now: datetime) -> str | None:
    """Get the page of ``card`` ready for the turn that is about to start and return its
    session; None when there is no such card."""
    return key(cfg, card) if _write(cfg, card, now) else None


def refresh(cfg: SecretaryConfig) -> None:
    """After a change of the list. The change stands even if this fails: the next message
    writes the pages again."""
    try:
        if file(cfg).exists():  # no card was talked about yet
            _write(cfg)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        print(f"cards: {type(exc).__name__}", file=sys.stderr, flush=True)
