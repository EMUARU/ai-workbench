"""The chat inside the phone panel: the same conversation as in OpenClaw, seen and sent
through this laptop (docs/panel.md, ADR 0025).

One conversation only, named in the settings. The phone never names a conversation, and
an event about any other one is dropped here, so nothing the phone sends can reach
another agent's chat. The Gateway token stays on this machine.

A message carries an id made on the phone. The Gateway keeps that id with the message and
takes it once per conversation, also after "new chat"; sending it again only asks what
became of it. ``session`` names the stored conversation the first try was meant for, so a
retry after that one was replaced is refused instead of being taken as new. Both together:
at most one copy (docs/panel.md, invariant 4).
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from ai_workbench.panel.gateway import SCOPES, STOP, Gateway, GatewayError, Refused
from ai_workbench.secretary.config import SecretaryConfig

TOKEN_ENV = "OPENCLAW_GATEWAY_TOKEN"  # noqa: S105 - the variable's name
SHOWN = 60  # messages when the chat opens
SHOWN_MAX = 500
MAX_SEND = 20_000  # characters
MAX_SHOWN = 40_000  # characters of one message; longer ones say so
BEAT_S = 15.0  # an empty line this often: finds out that a phone is gone
REREAD_S = 0.4  # changes in a row are read once
_KEY = re.compile(r"agent:[a-z0-9_-]+:[^\s]+")
_ID = re.compile(r"[0-9a-f]{32}")
_SESSION = re.compile(r"[A-Za-z0-9_-]{1,80}")


class ChatError(Exception):
    """Why a message was not taken, as a word the page knows."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def check(cfg: SecretaryConfig) -> None:
    """Raise ValueError, in words, when a chat setting cannot work."""
    if not isinstance(cfg.panel_chat, bool):
        raise ValueError("panel_chat 要是 true 或 false")
    if not cfg.panel_chat:
        return
    key = cfg.panel_chat_session
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        raise ValueError("panel_chat_session 要像 agent:main:main")
    if key.split(":")[1] == "private":
        raise ValueError("panel_chat_session 不能是私密代理的對話")
    if not isinstance(cfg.openclaw_config, str) or not cfg.openclaw_config:
        raise ValueError("開聊天要在 [paths] 寫 openclaw_config（openclaw.json 的位置）")


def _gateway(cfg: SecretaryConfig, scopes: tuple[str, ...] = SCOPES) -> Gateway:
    """Settings are read for every connection, so a changed token needs no restart."""
    try:
        data = json.loads(Path(cfg.openclaw_config).read_text(encoding="utf-8-sig"))
        gw = data["gateway"]
        port = gw.get("port", 18789)
        token = os.environ.get(TOKEN_ENV) or gw["auth"]["token"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GatewayError(f"openclaw_config: {type(exc).__name__}") from None
    if type(port) is not int or not isinstance(token, str) or not token:
        raise GatewayError("openclaw_config: no plain port and token")
    return Gateway(port, token, scopes)


# --- what the phone sees ------------------------------------------------------------------


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = (c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return "\n\n".join(t for t in texts if isinstance(t, str) and t.strip())


def _files(message: dict) -> int:
    content = message.get("content")
    if not isinstance(content, list):
        return 0
    seen = ("text", "thinking", "toolCall", "toolUse", "tool_use", "toolResult", "tool_result")
    return sum(1 for c in content if isinstance(c, dict) and c.get("type") not in seen)


def _row(m: object) -> dict | None:
    """One message for the page, or None for the machinery in between."""
    if not isinstance(m, dict):
        return None
    meta = m.get("__openclaw") if isinstance(m.get("__openclaw"), dict) else {}
    line = m.get("role") == "system" and meta.get("kind") == "reset"  # a new chat begins
    if not line and m.get("role") not in ("user", "assistant"):
        return None
    text, files = _text(m), _files(m)
    failed = m.get("stopReason") == "error"
    if not (line or text.strip() or files or failed):
        return None
    who = "line" if line else "them"
    if m["role"] == "user":
        origin = m.get("provenance")
        typed = not isinstance(origin, dict) or origin.get("kind") == "external_user"
        who = "me" if typed else "note"  # a note: written by a program, not by the owner
    key = str(m.get("idempotencyKey") or "")
    at = m.get("timestamp")
    return {
        "id": str(meta.get("id") or ""),
        "sent": key.removesuffix(":user") if who == "me" else "",
        "who": who,
        "text": "" if line else text[:MAX_SHOWN],
        "cut": len(text) > MAX_SHOWN or meta.get("truncated") is True,
        "files": files,
        "failed": failed,
        "at": datetime.fromtimestamp(at / 1000, UTC).isoformat()
        if isinstance(at, int | float) and 0 < at < 4e12
        else "",
    }


def talk(history: dict) -> dict:
    """The conversation as one picture; the page replaces what it had with it."""
    run = history.get("inFlightRun")
    run = run if isinstance(run, dict) else {}
    saying = str(run.get("text") or "")
    messages = []
    for m in history.get("messages") or []:
        row = _row(m)
        if row is None:
            continue
        meta = m.get("__openclaw")
        mine = isinstance(meta, dict) and run and meta.get("runId") == run.get("runId")
        if mine and row["who"] == "them" and row["text"].strip() in saying:
            continue  # already saved, and also in the words still being said: once is enough
        messages.append(row)
    pending = history.get("pendingInputs")
    waiting = []
    for p in (pending.get("items") or []) if isinstance(pending, dict) else []:
        if isinstance(p, dict) and p.get("state") == "queued" and (r := _row(p.get("message"))):
            waiting.append(r | {"sent": str(p.get("runId") or r["sent"])})
    info = history.get("sessionInfo")
    busy = isinstance(info, dict) and info.get("hasActiveRun") is True
    return {
        "session": str(history.get("sessionId") or ""),
        "messages": messages,
        "waiting": waiting,
        "more": history.get("hasMore") is True,
        "busy": busy or bool(run),
        "saying": saying[:MAX_SHOWN],
    }


def follow(cfg: SecretaryConfig, shown: int = SHOWN) -> Iterator[tuple[str, dict] | None]:
    """("talk", whole picture), ("say", new words) as they come, None as a heartbeat."""
    key = cfg.panel_chat_session
    shown = max(1, min(shown, SHOWN_MAX))
    with _gateway(cfg) as gw:
        gw.call("sessions.messages.subscribe", {"key": key})
        seen: dict[str, int] = {}  # run -> the last event already inside the picture
        stale, beat = True, time.monotonic()
        due = 0.0
        while True:
            now = time.monotonic()
            if stale and now >= due:
                history = gw.call("chat.history", {"sessionKey": key, "limit": shown})
                run = history.get("inFlightRun")
                if isinstance(run, dict) and type(run.get("textThroughEventSeq")) is int:
                    seen[str(run.get("runId"))] = run["textThroughEventSeq"]
                stale, due = False, time.monotonic() + REREAD_S
                yield "talk", talk(history)
                continue
            if now - beat >= BEAT_S:
                beat = now
                yield None
            event = gw.event(max(0.0, due - now) if stale else BEAT_S - (now - beat))
            payload = event.get("payload") if event else None
            if not isinstance(payload, dict) or payload.get("sessionKey") != key:
                continue  # another conversation, or about none
            if event["event"] == "chat":
                state = payload.get("state")
                if state != "delta":
                    stale |= state in ("final", "aborted", "error")
                    continue
                run, seq = str(payload.get("runId")), payload.get("seq")
                if type(seq) is int:
                    if seq <= seen.get(run, -1):
                        continue
                    seen[run] = seq
                words = payload.get("deltaText")
                if isinstance(words, str):
                    yield "say", {"run": run, "add": words, "anew": payload.get("replace") is True}
            elif event["event"] != "agent":  # a message saved, a new chat, ...
                stale = True


# --- what the phone sends -----------------------------------------------------------------


def send(cfg: SecretaryConfig, body: object) -> dict:
    """Hand one message to the conversation. Raises ChatError with the reason."""
    if not isinstance(body, dict):
        raise ChatError("bad")
    mid, text, session = body.get("id"), body.get("text"), body.get("session", "")
    if not isinstance(mid, str) or not _ID.fullmatch(mid):
        raise ChatError("bad")
    if not isinstance(text, str) or not text.strip():
        raise ChatError("bad")
    if len(text) > MAX_SEND:
        raise ChatError("long")
    if not isinstance(session, str) or (session and not _SESSION.fullmatch(session)):
        raise ChatError("bad")
    params = {"sessionKey": cfg.panel_chat_session, "message": text, "idempotencyKey": mid}
    if session:
        params["expectedSessionId"] = session
    with _gateway(cfg) as gw:
        try:
            gw.call("chat.send", params)
        except Refused as exc:
            if exc.reason == "session-incarnation-changed":
                raise ChatError("moved") from None
            if exc.code == "UNAVAILABLE" or exc.retryable:
                raise ChatError("later") from None
            raise ChatError("refused") from None
    return {"ok": True}


def stop(cfg: SecretaryConfig, _: object = None) -> dict:
    """End the answer in this one conversation, whoever asked for it."""
    with _gateway(cfg, STOP) as gw:
        try:
            gw.call("chat.abort", {"sessionKey": cfg.panel_chat_session})
        except Refused:
            raise ChatError("refused") from None
    return {"ok": True}
