"""The chat inside the phone panel: the same conversation as in OpenClaw, seen and sent
through this laptop (docs/panel.md, ADR 0025).

The owner's conversation is named in the settings. With ``panel_cards`` each card has one of
its own beside it, and the page shows them as one chat (ADR 0027). The phone only ever names
a card, never a conversation, and an event about any other one is dropped here, so nothing
the phone sends can reach another agent's chat. The Gateway token stays on this machine.

A message carries an id made on the phone. The Gateway keeps that id with the message and
takes it once per conversation, also after "new chat"; sending it again only asks what
became of it. ``session`` names the stored conversation the first try was meant for, so a
retry after that one was replaced is refused instead of being taken as new. Both together:
at most one copy (docs/panel.md, invariant 4).
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.panel import characters
from ai_workbench.panel.gateway import SCOPES, STOP, Gateway, GatewayError, Refused
from ai_workbench.secretary import cards
from ai_workbench.secretary.config import SecretaryConfig

TOKEN_ENV = "OPENCLAW_GATEWAY_TOKEN"  # noqa: S105 - the variable's name
SHOWN = 60  # messages when the chat opens
SHOWN_MAX = 500
MAX_SEND = 20_000  # characters
MAX_PHOTOS = 4  # in one message, other files included
MAX_PHOTO = 2_000_000  # bytes of one photo; the page makes them smaller before sending
MAX_FILE = 10_000_000  # bytes of one other file; OpenClaw reads PDFs up to 10 MB
MAX_ALL = 18_000_000  # bytes of a message's files: the Gateway takes 25 MiB, as base64
MAX_SOUND = 180 * 8000  # bytes: three minutes, one byte a sample
SOUND_PIECE = 32_000
# The recognizers under ``tools.media``: they hear the whole recording, then answer. One that
# listens along may close early with half of the words and call that complete.
FILES_EAR = "media-understanding"
WARMING = ("TALK_SESSION_CAPACITY", "talk-catalog-warming")
DRAIN_S = 15.0  # OpenClaw waits up to 5 s for last words
MAX_ALOUD = 200  # characters: the page sends one breath at a time
ALOUD_WAIT_S = 11.0  # the page then uses the phone's voice
SPEAKERS = ("", "microsoft", "tts-local-cli")  # none that could cost money
SOUNDS = (".mp3", ".ogg", ".opus", ".wav", ".webm")
OWN_ELSE = "zh-CN-XiaoyiNeural"  # reads on when a character cannot
_VOICE = re.compile(r"zh-[A-Za-z]+-[A-Za-z]+Neural")
HEAR_WAIT_S = 120.0  # a recognizer on this machine may take as long as the recording
PHOTO_WAIT_S = 60.0  # the Gateway saves files before it answers
MAX_SHOWN = 40_000  # characters of one message; longer ones say so
BEAT_S = 15.0  # an empty line this often: finds out that a phone is gone
REREAD_S = 0.4  # changes in a row are read once
AGAIN_S = 3.0  # busy with nothing being said: look again after this
LOOK_S = 1.0  # how soon a card that is talked about for the first time joins the chat
# OpenClaw needs its list of models in every turn, but its Codex plugin drops that list after
# five minutes, and then the owner's next message waits for a new one. Asked this often, the
# list is at most this long out of date, and no model is called.
WARM_S = 60.0
# As the Gateway writes keys itself; it folds other spellings, and events would not match.
_KEY = re.compile(r"agent:([a-z0-9](?:[a-z0-9_-]*[a-z0-9])?):[a-z0-9][a-z0-9:._+@!#/-]*")
_SWITCHED = re.compile(
    r"Model switched from \S+ to \S+(?: \([\w -]+\))?\."
    r"|This turn was routed back to `[^`]+` instead of using the configured backup `[^`]+`\."
    r"|Selected model \S+ restored \(was \S+\)\."
)
# Not in a file's name: what paths and Windows use, control characters, and marks that make
# "gpj.exe" look like "exe.jpg".
_NOT_IN_NAME = re.compile(
    r'[\\/:*?"<>|\x00-\x1f\x7f-\x9f\u061c\u200b\u200e\u200f\u2028-\u202e\u2066-\u2069\ufeff\ud800-\udfff]'
)
GIVEN = re.compile(r"artifact_managed_(?:media|image)_[0-9a-f-]{36}")  # a file in an answer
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
    if not isinstance(cfg.panel_voice, bool):
        raise ValueError("panel_voice 要是 true 或 false")
    if not isinstance(cfg.panel_cards, bool):
        raise ValueError("panel_cards 要是 true 或 false")
    if cfg.panel_speaker not in SPEAKERS:
        raise ValueError(f"panel_speaker 要留空，或是 {'、'.join(SPEAKERS[1:])} 其中一個")
    if not isinstance(cfg.panel_characters, str):
        raise ValueError("panel_characters 要留空，或是一個資料夾")
    port, free = cfg.panel_characters_port, cfg.panel_characters_free_mb
    clash = cfg.panel_characters and port == cfg.panel_port
    if type(port) is not int or not 1024 <= port <= 65535 or clash:
        raise ValueError("panel_characters_port 要是 1024 到 65535，而且不是小窗自己的")
    if type(free) is not int or free < 0:
        raise ValueError("panel_characters_free_mb 要是 0 以上的整數")
    if not cfg.panel_chat:
        if cfg.panel_voice or cfg.panel_cards or cfg.panel_speaker or cfg.panel_characters:
            raise ValueError(
                "panel_voice、panel_cards、panel_speaker 和 panel_characters 要先打開 panel_chat"
            )
        return
    characters.load(cfg)  # a mistake in the owner's file is said here
    key = cfg.panel_chat_session
    found = _KEY.fullmatch(key) if isinstance(key, str) else None
    if not found:
        raise ValueError(
            "panel_chat_session 要像 agent:main:main：小寫英文、數字和 : . _ - + @ ! # /"
        )
    if found[1] == "private":
        raise ValueError("panel_chat_session 不能是私密代理的對話")
    if not isinstance(cfg.openclaw_config, str) or not cfg.openclaw_config:
        raise ValueError("開聊天要在 [paths] 寫 openclaw_config（openclaw.json 的位置）")


def _gateway(
    cfg: SecretaryConfig, scopes: tuple[str, ...] = SCOPES, wait_s: float = 10.0
) -> Gateway:
    """Settings are read for every connection, so a changed token needs no restart."""
    try:
        data = json.loads(Path(cfg.openclaw_config).read_text(encoding="utf-8-sig"))
        gw = data["gateway"]
        port = gw.get("port", 18789)
        token = os.environ.get(TOKEN_ENV) or gw["auth"]["token"]
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        raise GatewayError(f"openclaw_config: {type(exc).__name__}") from None
    if type(port) is not int or not isinstance(token, str) or not token or "${" in token:
        raise GatewayError("openclaw_config: no plain port and token")
    return Gateway(port, token, scopes, wait_s)


# --- what the phone sees ------------------------------------------------------------------


def _text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    texts = (c.get("text") for c in content if isinstance(c, dict) and c.get("type") == "text")
    return "\n\n".join(t for t in texts if isinstance(t, str) and t.strip())


def _files(message: dict, meta: dict) -> tuple[int, int, list[str]]:
    """(photos, other files, their names as far as they are known). What came with a message
    is in ``media``, or in the content."""
    media = [m for m in meta.get("media") or [] if isinstance(m, dict)]
    # A picture that did not come from the camera button is known by its name, like a file.
    own = re.compile(r"photo-\d\.jpg|")
    kinds = [
        "file"
        if m.get("kind") == "image" and not own.fullmatch(str(m.get("fileName") or ""))
        else m.get("kind")
        for m in media
    ]
    names = [m.get("fileName") for m, kind in zip(media, kinds, strict=True) if kind != "image"]
    content = message.get("content")
    if not kinds and isinstance(content, list):
        seen = ("text", "thinking", "toolCall", "toolUse", "tool_use", "toolResult", "tool_result")
        kinds = [c.get("type") for c in content if isinstance(c, dict)]
        kinds = [k for k in kinds if k not in seen]
    photos = kinds.count("image")
    return (
        photos,
        len(kinds) - photos,
        [name for n in names if (name := plain_name(n))],
    )


def plain_name(name: object) -> str:
    """Without a path or signs that hide what kind of file it is."""
    return _NOT_IN_NAME.sub("_", name)[:120] if isinstance(name, str) else ""


def _given(message: dict) -> list[dict]:
    """The files the chief attached to an answer, which the phone can open (files.py).
    Without ``file``: one that OpenClaw would not attach."""
    out = []
    for c in message["content"] if isinstance(message.get("content"), list) else []:
        a = c.get("attachment", c) if isinstance(c, dict) else None
        fid = str(a.get("artifactId") or "") if isinstance(a, dict) else ""
        if refused := isinstance(a, dict) and c.get("type") == "attachment_error":
            fid = ""  # OpenClaw does not hand out this kind of file
        if not refused and not GIVEN.fullmatch(fid):
            continue
        size, kind = a.get("sizeBytes"), a.get("mimeType")
        out.append(
            {
                "file": fid,
                "large": refused and a.get("code") != "unsupported-format",
                "name": plain_name(a.get("label") or a.get("alt") or a.get("fileName")) or "檔案",
                "size": size if type(size) is int and size > 0 else 0,
                "image": kind in ("image/png", "image/jpeg", "image/gif", "image/webp"),
            }
        )
    return out


def _switched(m: dict) -> bool:
    """OpenClaw's own note that another model took over. The owner talks to one chief."""
    mirror = m.get("openclawDeliveryMirror")
    return m.get("role") == "assistant" and (
        str(m.get("idempotencyKey") or "").startswith(
            ("model-fallback:", "model-fallback-restored:")
        )
        or (isinstance(mirror, dict) and mirror.get("kind") == "model-fallback")
        or _SWITCHED.fullmatch(_text(m).strip()) is not None
    )


def _row(m: object) -> dict | None:
    """One message for the page, or None for the machinery in between."""
    if not isinstance(m, dict):
        return None
    meta = m.get("__openclaw") if isinstance(m.get("__openclaw"), dict) else {}
    line = m.get("role") == "system" and meta.get("kind") == "reset"  # a new chat begins
    if not line and m.get("role") not in ("user", "assistant"):
        return None
    if _switched(m):
        return None
    text, (photos, files, names) = _text(m), _files(m, meta)
    failed = m.get("stopReason") == "error"
    if not (line or text.strip() or photos or files or failed):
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
        "photos": photos,
        "files": files,
        "names": names,
        "given": _given(m) if who == "them" else [],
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
        "run": str(run.get("runId") or ""),
        "saying": saying[:MAX_SHOWN],
    }


def _said(payload: dict, before: str | None) -> str | None:
    """All a run has said, after this event. The first event on a connection carries the
    whole; later ones only what is new, or a replacement."""
    message, words = payload.get("message"), payload.get("deltaText")
    words = words if isinstance(words, str) else ""
    if payload.get("replace") is True:
        return words  # often nothing: what was said is a saved message from now on
    if isinstance(message, dict):
        return _text(message) or (before or "") + words
    return None if before is None else before + words


@dataclass
class _One:
    """One conversation of those that make up the chat, as this connection knows it."""

    card: str
    # What each run has said so far, as its events tell it, and what the page shows. They
    # differ after a picture: it can hold words whose events are still on their way.
    live: dict[str, str] = field(default_factory=dict)
    shown_run: str = ""
    shown_text: str = ""
    through: int = -1  # events up to this number on this connection are older than the picture
    read: float = float("-inf")  # when the picture was made
    stale: bool = True
    due: float = 0.0  # when to read again, if stale

    def tag(self, data: dict) -> dict:
        return data | {"card": self.card} if self.card else data

    def again(self) -> None:
        self.stale, self.due = True, self.read + REREAD_S

    def picture(self, history: dict) -> dict:
        run = history.get("inFlightRun")
        if isinstance(run, dict) and type(run.get("textThroughEventSeq")) is int:
            self.through = run["textThroughEventSeq"]
        self.stale, self.read = False, time.monotonic()
        picture = talk(history)
        self.shown_run, self.shown_text = picture["run"], picture["saying"]
        if picture["busy"] and not picture["run"]:
            # Between the last word and the end, or waiting for its turn. No event is sure to
            # follow, so look again instead of saying "busy" for ever.
            self.stale, self.due = True, self.read + AGAIN_S
        return self.tag(picture)

    def heard(self, event: dict, payload: dict) -> Iterator[tuple[str, dict]]:
        if event["event"] != "chat":
            if event["event"] != "agent":  # a message saved, a new chat, ...
                self.again()
            return
        state, run = payload.get("state"), str(payload.get("runId"))
        if state == "error":
            yield "lost", self.tag({"id": run})
        if state != "delta":
            self.live.pop(run, None)
            if state in ("final", "aborted", "error"):
                self.again()
            return
        if (whole := _said(payload, self.live.get(run))) is None:
            self.again()  # came in halfway, and nothing says what was before
            return
        self.live[run] = whole
        whole, seq = whole[:MAX_SHOWN], event.get("seq")
        if type(seq) is int and seq <= self.through:
            return
        same = run == self.shown_run
        if same and self.shown_text.startswith(whole):
            return  # the page already has these words, maybe more
        grows = same and whole.startswith(self.shown_text)
        add = whole[len(self.shown_text) :] if grows else whole
        self.shown_run, self.shown_text = run, whole
        yield "say", self.tag({"run": run, "add": add, "anew": not grows})


@contextmanager
def _spared(one: _One) -> Iterator[None]:
    """A card whose conversation the Gateway refuses is left out; the rest goes on."""
    try:
        yield
    except Refused:
        if not one.card:
            raise
        one.stale = False


def _warm(cfg: SecretaryConfig) -> None:
    found = _KEY.fullmatch(cfg.panel_chat_session)
    with contextlib.suppress(GatewayError), _gateway(cfg) as gw:
        gw.call("models.list", {"agentId": found[1] if found else "main"})


def follow(
    cfg: SecretaryConfig, shown: int = SHOWN, with_cards: bool = True
) -> Iterator[tuple[str, dict] | None]:
    """("talk", whole picture), ("say", new words) as they come, None as a heartbeat.

    ("lost", id): the run of that message ended in an error. The next picture shows
    whether the message itself was kept; the Gateway can take a message and then drop it.
    A dropped id never works again: sending it once more needs a new one.

    Each is about one conversation: the owner's, or with ``card`` in it, that card's. A
    picture of a card also has its ``title`` and ``space``, the owner's has ``cards``: those
    whose pictures belong to this connection. A page from before cards does not ask for them.
    """
    shown = max(1, min(shown, SHOWN_MAX))
    ones: dict[str, _One] = {}
    with_cards = with_cards and cfg.panel_cards
    known: dict[str, dict] = {}
    with _gateway(cfg) as gw:
        beat, look, warm = time.monotonic(), 0.0, 0.0
        while True:
            now = time.monotonic()
            if now >= warm:
                warm = now + WARM_S  # beside this one, which the owner is looking at
                threading.Thread(target=_warm, args=(cfg,), daemon=True).start()
            if now >= look:
                look = now + LOOK_S if with_cards else float("inf")
                known |= cards.talked(cfg) if with_cards else {}
                for card in ["", *known]:
                    if (key := cards.key(cfg, card)) not in ones:
                        ones[key] = _One(card)
                        with _spared(ones[key]):
                            gw.call("sessions.messages.subscribe", {"key": key})
            ready = [(k, one) for k, one in ones.items() if one.stale and now >= one.due]
            for key, one in ready:
                history = None
                with _spared(one):
                    history = gw.call("chat.history", {"sessionKey": key, "limit": shown})
                if history is not None:
                    about = known[one.card] if one.card else {"cards": [*known]}
                    yield "talk", one.picture(history) | (about if with_cards else {})
            if ready:
                continue
            if now - beat >= BEAT_S:
                beat = now
                yield None
            until = min(
                [beat + BEAT_S, look, warm, *(one.due for one in ones.values() if one.stale)]
            )
            event = gw.event(max(0.0, until - now))
            payload = event.get("payload") if event else None
            if isinstance(payload, dict) and payload.get("sessionKey") in ones:  # else: not ours
                yield from ones[payload["sessionKey"]].heard(event, payload)


# --- what the phone sends -----------------------------------------------------------------


def _photos(raw: object) -> list[dict]:
    """The photos as the Gateway takes them. Only JPEG: the page turns every picture into
    one, which also leaves out where and when it was taken."""
    if not isinstance(raw, list) or len(raw) > MAX_PHOTOS:
        raise ChatError("bad")
    out = []
    for n, data in enumerate(raw, 1):
        try:
            photo = base64.b64decode(data, validate=True) if isinstance(data, str) else b""
        except ValueError:
            raise ChatError("bad") from None
        if not photo.startswith(b"\xff\xd8\xff") or len(photo) > MAX_PHOTO:
            raise ChatError("bad")
        about = {"type": "image", "mimeType": "image/jpeg", "fileName": f"photo-{n}.jpg"}
        out.append(about | {"content": data})
    return out


def _others(raw: object) -> list[dict]:
    """Files that are no photos, as they are. The name says what kind it is; the Gateway
    looks into the file itself too, and saves it under a name of its own."""
    if not isinstance(raw, list) or len(raw) > MAX_PHOTOS:
        raise ChatError("bad")
    out = []
    for f in raw:
        name, data = (f.get("name"), f.get("data")) if isinstance(f, dict) else (None, None)
        try:
            size = len(base64.b64decode(data, validate=True)) if isinstance(data, str) else 0
        except ValueError:
            raise ChatError("bad") from None
        if not isinstance(name, str) or any("\ud800" <= c <= "\udfff" for c in name):
            raise ChatError("bad")
        name = _NOT_IN_NAME.sub("_", name).strip(" .")[-120:] or "檔案"
        if size > MAX_FILE:
            raise ChatError("big")
        if not size:
            raise ChatError("bad")
        out.append({"type": "file", "fileName": name, "content": data})
    return out


def _about(cfg: SecretaryConfig, body: object, *, note: bool = False) -> str:
    """The conversation meant by ``card``; to say something in it, it must be on the list."""
    card = body.get("card", "") if isinstance(body, dict) else ""
    if card == "":
        return cfg.panel_chat_session
    if not isinstance(card, str) or not cards.ID.fullmatch(card):
        raise ChatError("bad")
    if not cfg.panel_cards:  # switched off while the words waited on the phone
        raise ChatError("nocard")
    if not note:
        return cards.key(cfg, card)
    try:
        key = cards.note(cfg, card, datetime.now(ZoneInfo(cfg.timezone)))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        raise ChatError("broken") from None  # without its page it would not know the matter
    if key is None:
        raise ChatError("nocard")
    return key


def spent(cfg: SecretaryConfig, card: str) -> dict | None:
    """What the conversation about ``card`` used so far, as OpenClaw counted it; None when
    nothing was said or OpenClaw does not know."""
    # From its beginning: OpenClaw itself would count 30 days, and only since a reset.
    ask = {"key": cards.key(cfg, card), "range": "all", "groupBy": "family"}
    with _gateway(cfg) as gw:
        try:
            found = gw.call("sessions.usage", ask).get("sessions")
        except Refused:
            return None
    use = found[0].get("usage") if isinstance(found, list) and found else None
    if not isinstance(use, dict):
        return None

    def count(of: object, name: str) -> int:
        n = of.get(name) if isinstance(of, dict) else None
        return round(n) if isinstance(n, int | float) and n > 0 else 0

    wait = use.get("latency")
    return {
        "answers": count(use.get("messageCounts"), "assistant"),
        "tokens": count(use, "totalTokens"),
        "again": count(use, "cacheRead"),  # read before, and cheap
        "seconds": round(count(wait, "avgMs") / 1000),
    }


def send(cfg: SecretaryConfig, body: object) -> dict:
    """Hand one message to the conversation. Raises ChatError with the reason.

    No error means the Gateway accepted it, not yet that it is in the conversation: that is
    when a picture shows its id. While a conversation is new and has no ``session``, the
    page must wait for that before it sends the next one.
    """
    if not isinstance(body, dict):
        raise ChatError("bad")
    mid, text, session = body.get("id"), body.get("text"), body.get("session", "")
    if not isinstance(mid, str) or not _ID.fullmatch(mid):
        raise ChatError("bad")
    files = _photos(body.get("photos", [])) + _others(body.get("files", []))
    if len(files) > MAX_PHOTOS:
        raise ChatError("bad")
    if sum(len(f["content"]) for f in files) > MAX_ALL * 4 // 3 + 16:
        raise ChatError("big")
    if not isinstance(text, str) or not (text.strip() or files):
        raise ChatError("bad")
    if any("\ud800" <= c <= "\udfff" for c in text):
        raise ChatError("bad")  # half a character: cannot be sent as text
    if len(text) > MAX_SEND:
        raise ChatError("long")
    if not isinstance(session, str) or (session and not _SESSION.fullmatch(session)):
        raise ChatError("bad")
    key = _about(cfg, body, note=True)
    params = {"sessionKey": key, "message": text, "idempotencyKey": mid}
    if session:
        params["expectedSessionId"] = session
    if files:
        params["attachments"] = files
    with _gateway(cfg, wait_s=PHOTO_WAIT_S if files else 10.0) as gw:
        try:
            if files:
                # OpenClaw shows the model only the names of files that wait behind an
                # answer (seen with 2026.12.10). The page tries again when it has ended.
                now = talk(
                    gw.call("chat.history", {"sessionKey": params["sessionKey"], "limit": 1})
                )
                if now["busy"] or now["waiting"]:
                    raise ChatError("busy")
            gw.call("chat.send", params)
        except Refused as exc:
            if exc.reason == "session-incarnation-changed":
                raise ChatError("moved") from None
            if exc.reason == "chat-input-cancelled":
                raise ChatError("cancelled") from None
            if exc.code == "UNAVAILABLE" or exc.retryable:
                raise ChatError("later") from None
            raise ChatError("refused") from None
    return {"ok": True}


def hear(cfg: SecretaryConfig, body: object) -> dict:
    """What was said in a recording, as ``text``. Nothing is sent to the conversation and
    nothing is kept here. OpenClaw's own dictation does the work, with the recognizer that
    is set there; ``sound`` is base64 of G.711 mu-law, 8000 samples a second."""
    sound = body.get("sound") if isinstance(body, dict) else None
    if not cfg.panel_voice or not isinstance(sound, str) or not sound.isascii():
        raise ChatError("bad")
    try:
        raw = base64.b64decode(sound, validate=True)
    except ValueError:
        raise ChatError("bad") from None
    if not 0 < len(raw) <= MAX_SOUND:
        raise ChatError("bad")
    asked = {"mode": "transcription", "transport": "gateway-relay", "brain": "none"}
    with _gateway(cfg, wait_s=HEAR_WAIT_S) as gw:
        try:
            # Without a recognizer set by the owner, OpenClaw takes any service it has a key
            # for. That may cost money and sends the sound elsewhere: never by itself.
            key = {"sessionKey": cfg.panel_chat_session}
            ears = gw.call("talk.catalog", key).get("transcription")
            if not isinstance(ears, dict) or ears.get("source") != FILES_EAR:
                raise ChatError("deaf")
            made = gw.call("talk.session.create", asked | key)
            sid, kind = made.get("sessionId"), made.get("audio")
            if kind != {"inputEncoding": "g711_ulaw", "inputSampleRateHz": 8000}:
                raise ChatError("deaf")  # another kind of recognizer; closing ends the session
            for at in range(0, len(raw), SOUND_PIECE):
                piece = base64.b64encode(raw[at : at + SOUND_PIECE]).decode()
                gw.call("talk.session.appendAudio", {"sessionId": sid, "audioBase64": piece})
            gw.call("talk.session.close", {"sessionId": sid})
        except Refused as exc:
            raise ChatError("later" if exc.reason in WARMING else "deaf") from None
        # A recognizer that works with files has finished now; one that listens along may
        # still send its last words, until "close". Without that the text is not whole.
        texts, whole, end = [], False, time.monotonic() + DRAIN_S
        while not whole and (event := gw.event(max(0.0, end - time.monotonic()))) is not None:
            said = event.get("payload")
            if event.get("event") != "talk.event" or not isinstance(said, dict):
                continue
            if said.get("transcriptionSessionId") != made.get("transcriptionSessionId", sid):
                continue
            if said.get("type") == "transcript" and said.get("final") is True:
                texts.append(str(said.get("text") or "").strip())
            elif said.get("type") == "error":
                break
            elif said.get("type") == "close":
                whole = said.get("reason") != "error"
                if not whole:
                    break
    if not whole:
        raise ChatError("part")
    text = "\n".join(t for t in texts if t)
    if not text:
        raise ChatError("unheard")
    return {"text": text[:MAX_SEND]}


def ready(cfg: SecretaryConfig, body: object = None) -> dict:
    """The owner begins to speak: a second of silence makes a recognizer that has to load
    something do it now, while they talk, and not after the last word."""
    with contextlib.suppress(ChatError, GatewayError):
        hear(cfg, {"sound": base64.b64encode(b"\xff" * 8000).decode()})
    return {"ok": True}


def aloud(cfg: SecretaryConfig, body: object) -> dict:
    """One sentence as ``sound`` (base64 of a sound file), made by the voice that the owner
    set and by no other: OpenClaw would go on to the next service it has a key for. A
    character that cannot speak now hands over to ``panel_speaker``."""
    text = body.get("text") if isinstance(body, dict) else None
    name = body.get("voice") if isinstance(body, dict) else None
    if not isinstance(text, str) or not 0 < len(text.strip()) <= MAX_ALOUD:
        raise ChatError("bad")
    wait_s = ALOUD_WAIT_S
    if isinstance(name, str) and name in characters.names(cfg):
        began = time.monotonic()
        try:
            return {"sound": base64.b64encode(characters.say(cfg, name, text)).decode()}
        except characters.Unready:
            wait_s -= time.monotonic() - began
        if not cfg.panel_speaker:
            raise ChatError("mute")
        name = OWN_ELSE
    if not cfg.panel_speaker:
        raise ChatError("bad")
    asked = {"text": text, "provider": cfg.panel_speaker}  # naming it turns the others off
    if cfg.panel_speaker == "microsoft":
        if not isinstance(name, str) or not _VOICE.fullmatch(name):
            raise ChatError("bad")
        asked["voiceId"] = name
    with _gateway(cfg, wait_s=max(1.0, wait_s)) as gw:
        try:
            made = gw.call("tts.convert", asked)
        except Refused:
            raise ChatError("mute") from None
    if made.get("provider") != cfg.panel_speaker:
        raise ChatError("mute")
    file = Path(str(made.get("audioPath")))
    try:
        if file.suffix not in SOUNDS or file.stat().st_size > MAX_ALL:
            raise ChatError("mute")
        return {"sound": base64.b64encode(file.read_bytes()).decode()}
    except OSError:
        raise ChatError("mute") from None


def wake(cfg: SecretaryConfig, body: object) -> dict:
    """An answer that will be read aloud was asked for: the character gets ready meanwhile."""
    name = body.get("voice") if isinstance(body, dict) else None
    if isinstance(name, str) and name in characters.names(cfg):
        with contextlib.suppress(characters.Unready):
            characters.wake(cfg, name)
    return {"ok": True}


def stop(cfg: SecretaryConfig, body: object = None) -> dict:
    """End the answer in this one conversation, whoever asked for it. With ``run``, only
    that answer: messages that wait behind it stay."""
    run = body.get("run") if isinstance(body, dict) else None
    if run is not None and not (isinstance(run, str) and _SESSION.fullmatch(run)):
        raise ChatError("bad")
    params = {"sessionKey": _about(cfg, body)} | ({"runId": run} if run else {})
    with _gateway(cfg, STOP) as gw:
        try:
            gw.call("chat.abort", params)
        except Refused:
            raise ChatError("refused") from None
    return {"ok": True}
