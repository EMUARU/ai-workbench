"""Which conversation belongs to which card (ADR 0027).

The owner sees one chat; behind it a card has an OpenClaw session of its own, so a turn
about it does not carry everything else that was ever said. ``cards.json``, next to the
owner's list, names those sessions for the plugins that run inside OpenClaw: the page to
start from, the title and the space. It is written right before a message goes out
(``note``) and after every change of the list (``refresh``), so also a turn that waited
starts from the page as it is then.

A project has a conversation of its own too, for what is about no single card. It is kept
the same way, under the project's id.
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
from ai_workbench.secretary.commitments import CommitmentStore, Space, page, space_page
from ai_workbench.secretary.config import SecretaryConfig

ID = re.compile(r"C[0-9]{4}-[0-9]{1,6}|S[0-9]{1,6}")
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


def rows(cfg: SecretaryConfig) -> dict[str, dict]:
    """Every conversation about something, by its session."""
    return _read(file(cfg))


def talked(cfg: SecretaryConfig) -> dict[str, dict]:
    """The cards that were talked about, the last one first, each with its ``title`` and the
    id of its ``space``."""
    try:
        rows = _read(file(cfg)).values()
    except OSError:
        return {}  # asked again a moment later
    last = sorted(rows, key=lambda v: str(v["talked"]), reverse=True)[:SHOWN]
    return {
        v["card"]: {"title": str(v.get("title", "")), "space": str(v.get("space_id", ""))}
        for v in last
    }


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
        known = items | spaces  # what was said in a closed project stays in the chat
        if card and (card not in known or known[card].status == "closed"):
            return False
        if card:
            rows[key(cfg, card)] = {"card": card, "talked": now.isoformat(timespec="seconds")}
        newest = sorted(rows.items(), key=lambda kv: str(kv[1]["talked"]))[-KEPT:]
        out = {}
        for session, row in newest:
            if (c := known.get(row["card"])) is None:
                continue
            if isinstance(c, Space):
                title, space, words = c.name, c, space_page(c, list(items.values()))
            else:
                title, space = c.text, spaces.get(c.space)
                words = page(c, space.name if space else "")
            out[session] = {
                "card": c.id, "title": title, "space": space.name if space else EVERYDAY,
                "space_id": space.id if space else "", "page": words, "talked": row["talked"],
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
