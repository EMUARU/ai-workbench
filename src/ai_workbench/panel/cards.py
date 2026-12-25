"""Which conversation belongs to which card (ADR 0027).

The owner sees one chat; behind it a card has an OpenClaw session of its own, so a turn
about it does not carry everything else that was ever said. ``cards.json``, next to the
owner's list, names those sessions for the plugins that run inside OpenClaw: the page to
start from, the title and the space. It is written here, right before a message goes out, so
a turn always starts from the page as it is then.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path

from ai_workbench import filelock
from ai_workbench.secretary.commitments import CommitmentStore, page
from ai_workbench.secretary.config import SecretaryConfig

ID = re.compile(r"C\d{4}-\d{1,6}")
SHOWN = 12  # cards whose talk is in the chat, the last ones talked about
KEPT = 300
EVERYDAY = "日常"  # the space of a card that belongs to no project
WAIT_S = 4.0


def file(cfg: SecretaryConfig) -> Path:
    return Path(cfg.commitments_file).with_name("cards.json")


def key(cfg: SecretaryConfig, card: str) -> str:
    """The card's session, with the agent of the owner's own chat."""
    if not card:
        return cfg.panel_chat_session
    agent = cfg.panel_chat_session.split(":")[1]
    return f"agent:{agent}:card-{card.lower()}"


def _read(path: Path) -> dict[str, dict]:
    """Broken or missing is empty: it is made again from the list, card by card."""
    try:
        found = json.loads(path.read_text(encoding="utf-8"))
        return {k: v for k, v in found.items() if ID.fullmatch(v["card"]) and v["talked"]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def talked(cfg: SecretaryConfig) -> list[str]:
    """The cards that were talked about, the last one first."""
    rows = sorted(_read(file(cfg)).values(), key=lambda v: str(v["talked"]), reverse=True)
    return [v["card"] for v in rows[:SHOWN]]


def note(cfg: SecretaryConfig, card: str, now: datetime) -> str | None:
    """Write down the page of ``card`` for the turn that is about to start and return its
    session; None when there is no such card."""
    store = CommitmentStore(cfg.commitments_file)
    path = file(cfg)
    with filelock.locked(path, WAIT_S):
        c = store.all().get(card) if store.path.is_file() else None
        if c is None:
            return None
        space = store.spaces().get(c.space)
        rows = _read(path)
        rows[key(cfg, card)] = {
            "card": c.id,
            "title": c.text,
            "space": space.name if space else EVERYDAY,
            "page": page(c, space.name if space else ""),
            "talked": now.isoformat(timespec="seconds"),
        }
        newest = sorted(rows.items(), key=lambda kv: str(kv[1]["talked"]))[-KEPT:]
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(
            json.dumps(dict(newest), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(tmp, path)
    return key(cfg, card)
