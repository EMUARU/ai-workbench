"""Files of the conversations: what the chief made and what the owner sent (docs/panel.md).

OpenClaw keeps them and lists them per conversation. The panel copies nothing; it passes one
file on when the owner opens it. The phone names a card and OpenClaw's id for the file, never
a path, so only what the chief attached to an answer in the owner's own chat can be opened.
"""

from __future__ import annotations

import http.client
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import NamedTuple

from ai_workbench.panel import chat, find
from ai_workbench.panel.gateway import GatewayError, Refused
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

MOST = 200  # files, the newest
CONVERSATIONS = 40  # each is asked for apart; the ones talked about last
LONG_S = 20.0
_PLACE = re.compile(r"/api/chat/media/outgoing/[A-Za-z0-9%._~/-]+\?mediaTicket=[A-Za-z0-9%._~-]+")
_KIND = re.compile(r"[a-z]+/[a-z0-9][a-z0-9.+-]{0,100}")


class File(NamedTuple):
    name: str
    kind: str
    size: int
    body: http.client.HTTPResponse


def listing(cfg: SecretaryConfig, body: object = None) -> dict:
    """The files of every conversation, the newest first. ``more``: some may be missing."""
    try:
        store = CommitmentStore(cfg.commitments_file)
        spaces = store.spaces().values() if cfg.panel_cards else []
        known = find._known(cfg, {s.id for s in spaces if s.status == "open"})
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise chat.ChatError("broken") from None
    out, more, end = [], len(known) > CONVERSATIONS, time.monotonic() + LONG_S
    with chat._gateway(cfg, wait_s=LONG_S) as gw:
        for key, place in [*known.items()][:CONVERSATIONS]:
            if time.monotonic() > end:
                more = True
                break
            try:
                answer = gw.call("artifacts.list", {"sessionKey": key})
            except Refused:
                continue  # a card nobody has talked about yet has no conversation
            got = answer.get("attachments")
            got = got if isinstance(got, dict) else {}
            before = len(out)
            more |= got.get("truncated") is True
            session = got.get("sessionId") if isinstance(got.get("sessionId"), str) else ""
            for m in _list(got.get("messages")):
                if row := chat._row(m):
                    out += _of(row, place, session)
            out += _unplaced(answer, place, {f["file"].get("file") for f in out[before:]})
    out.sort(key=lambda f: f["at"], reverse=True)
    return {"items": out[:MOST], "more": more or len(out) > MOST}


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _unplaced(answer: dict, place: dict, seen: set) -> list[dict]:
    """Sound and film of the chief's: OpenClaw lists them without the message they came in."""
    where = place | {"id": "", "session": "", "who": "them", "at": ""}
    blocks = [
        {"artifactId": a.get("id"), "label": a.get("title")} | a
        for a in _list(answer.get("artifacts"))
        if isinstance(a, dict) and a.get("id") not in seen
    ]
    return [where | {"file": g} for g in chat._given({"content": blocks})]


def _of(row: dict, place: dict, session: str) -> list[dict]:
    where = place | {"id": row["id"], "session": session, "who": row["who"], "at": row["at"]}
    if row["who"] == "them":
        return [where | {"file": g} for g in row["given"] if g["file"]]
    if row["who"] != "me":
        return []
    sent = [{"name": n} for n in row["names"]]
    if row["photos"]:
        sent.append({"name": f"{row['photos']} 張照片"})
    return [where | {"file": s} for s in sent]


@contextmanager
def opened(cfg: SecretaryConfig, card: str, fid: str) -> Iterator[File]:
    """One file the chief attached, to be read and passed on."""
    if not chat.GIVEN.fullmatch(fid):
        raise chat.ChatError("bad")
    key = chat._about(cfg, {"card": card} if card else {})
    with chat._gateway(cfg) as gw:
        try:
            got = gw.call("artifacts.download", {"sessionKey": key, "artifactId": fid})
        except Refused:
            raise chat.ChatError("gone") from None
        port = gw.port
    url, about = got.get("url"), got.get("artifact")
    # A path on the Gateway itself, with a ticket for this one file. Nothing else is fetched.
    if not isinstance(url, str) or not _PLACE.fullmatch(url) or not isinstance(about, dict):
        raise chat.ChatError("gone")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=LONG_S)
    try:
        conn.request("GET", url)
        res = conn.getresponse()
        if res.status != 200 or res.length is None:
            raise chat.ChatError("gone")
        kind = str(about.get("mimeType") or "").lower()
        yield File(
            chat.plain_name(about.get("title")) or "檔案",
            kind if _KIND.fullmatch(kind) else "application/octet-stream",
            res.length,
            res,
        )
    except http.client.HTTPException as exc:
        raise GatewayError(type(exc).__name__) from exc
    finally:
        conn.close()
