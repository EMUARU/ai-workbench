"""The private chat in the phone panel (ADR 0034, docs/panel.md 「私密模式」).

It is a page of its own with a server side of its own. The everyday chat cannot name a
private conversation (``chat.check``), and this one can name nothing else: the laptop picks
the conversation, and it is always one of ``private_agent``.

Getting in (``panel_private``): with ``"lock"`` a PIN, or a secret that the phone gives out
only after a fingerprint or its own screen lock (the WebAuthn ``prf`` extension). Only
hashes of both are kept, and wrong PINs have to wait longer and longer. What the phone gets
for it is a pass that lives in the page's memory, so closing the page is leaving. It ends by
itself after ``panel_private_leave_min`` minutes without a touch; an answer that is still
being written does not count as one. Restarting the panel ends every visit.

Every visit begins a new conversation, because OpenClaw can delete a whole conversation but
not what was said before a ``/new`` (``secretary/private_chats.py``).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from ai_workbench.panel import chat
from ai_workbench.panel.chat import ChatError
from ai_workbench.panel.gateway import STOP, GatewayError
from ai_workbench.secretary import private_chats
from ai_workbench.secretary.config import SecretaryConfig

FILE = "private-lock.json"  # backup.py keeps it on this machine
HOWS = ("off", "lock", "confirm", "open")
PIN_MIN, PIN_MAX = 6, 64
FREE_TRIES = 5  # wrong PINs before the first wait
WAIT_S, WAIT_MOST_S = 60, 3600
MAX_KEYS = 5  # phones with a fingerprint
MAX_VISITS = 4
MAX_LISTED = 50
_CREDENTIAL = re.compile(r"[A-Za-z0-9_-]{16,1400}")  # base64url


def check(cfg: SecretaryConfig) -> None:
    """Raise ValueError, in words, when a setting cannot work."""
    if cfg.panel_private not in HOWS:
        raise ValueError(f"panel_private 要是 {'、'.join(HOWS)} 其中一個")
    if cfg.panel_private == "off":
        return
    if not cfg.panel_chat:
        raise ValueError("panel_private 要先打開 panel_chat")
    minutes = cfg.panel_private_leave_min
    if isinstance(minutes, bool) or not isinstance(minutes, int | float) or not 1 <= minutes <= 720:
        raise ValueError("panel_private_leave_min 要是 1 到 720 之間的數字")
    try:
        private_chats._agent(cfg)
    except private_chats.PrivateChatsError as exc:
        raise ValueError(str(exc)) from None


def _pin_hash(pin: str, salt: bytes) -> str:
    return hashlib.scrypt(pin.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def _secret(raw: object) -> str:
    """The hash of a phone's secret: 32 random bytes, so nothing slow is needed."""
    try:
        data = base64.b64decode(raw, validate=True) if isinstance(raw, str) else b""
    except ValueError:
        data = b""
    if len(data) != 32:
        raise ChatError("bad")
    return hashlib.sha256(data).hexdigest()


def reset(cfg: SecretaryConfig) -> bool:
    """Forgets the PIN and the fingerprints; for the owner at this machine."""
    try:
        (Path(cfg.state_dir) / FILE).unlink()
    except FileNotFoundError:
        return False
    return True


@dataclass
class _Visit:
    key: str  # the conversation
    seen: float  # the last touch


class Room:
    """What the page can ask for. Each act takes the body of the request."""

    def __init__(
        self,
        cfg: SecretaryConfig,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], float] = time.time,
    ) -> None:
        self.cfg, self._clock, self._now = cfg, clock, now
        self._lock = threading.RLock()
        self._visits: dict[str, _Visit] = {}

    # --- the lock ---------------------------------------------------------------------

    def _load(self) -> dict:
        try:
            text = (Path(self.cfg.state_dir) / FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return {"pin": None, "keys": [], "wrong": 0, "until": 0}
        except (OSError, ValueError):
            raise ChatError("broken") from None
        try:
            data = json.loads(text)
            bytes.fromhex(data["pin"]["salt"])
            if not (
                isinstance(data["pin"]["salt"], str)
                and isinstance(data["pin"]["hash"], str)
                and all(isinstance(k[x], str) for k in data["keys"] for x in ("id", "salt", "hash"))
                and type(data["wrong"]) is int
                and isinstance(data["until"], int | float)
            ):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise ChatError("broken") from None  # never like "no PIN yet"
        return data

    def _save(self, data: dict) -> None:
        path = Path(self.cfg.state_dir) / FILE
        tmp = path.with_name(f"{FILE}.{os.getpid()}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump(data, f)
            os.replace(tmp, path)
        except OSError:
            raise ChatError("broken") from None

    def _try_pin(self, data: dict, pin: object) -> None:
        """Raises unless it is the PIN. Counted before the look, so that asking many times at
        once, or stopping the panel, wins nothing."""
        if not isinstance(pin, str) or len(pin) > PIN_MAX:
            raise ChatError("bad")
        # The clock may have been set back: then the wait is not longer than it was made for.
        if 0 < data["until"] - self._now() <= WAIT_MOST_S:
            raise ChatError("wait")
        data["wrong"] += 1
        if (over := data["wrong"] - FREE_TRIES) >= 0:
            data["until"] = self._now() + min(WAIT_MOST_S, WAIT_S * 2 ** min(over, 10))
        self._save(data)
        found = _pin_hash(pin, bytes.fromhex(data["pin"]["salt"]))
        if not hmac.compare_digest(found, data["pin"]["hash"]):
            raise ChatError("wrong")
        data["wrong"], data["until"] = 0, 0
        self._save(data)

    @staticmethod
    def _new_pin(pin: object) -> dict:
        if not isinstance(pin, str) or not PIN_MIN <= len(pin) <= PIN_MAX or not pin.isprintable():
            raise ChatError("short")
        salt = os.urandom(16)
        return {"salt": salt.hex(), "hash": _pin_hash(pin, salt)}

    def _enter(self) -> dict:
        now = self._clock()
        token = secrets.token_urlsafe(32)
        self._drop_old(now)
        while len(self._visits) >= MAX_VISITS:
            del self._visits[min(self._visits, key=lambda t: self._visits[t].seen)]
        self._visits[token] = _Visit(self._new_key(), now)
        return {"token": token, "minutes": self.cfg.panel_private_leave_min}

    def _new_key(self) -> str:
        return f"agent:{private_chats._agent(self.cfg)}:panel-{secrets.token_hex(8)}"

    def _drop_old(self, now: float) -> None:
        most = self.cfg.panel_private_leave_min * 60
        for token in [t for t, v in self._visits.items() if now - v.seen >= most]:
            del self._visits[token]

    def _visit(self, body: object, touch: bool = True) -> _Visit:
        token = body.get("token") if isinstance(body, dict) else None
        with self._lock:
            now = self._clock()
            self._drop_old(now)
            visit = self._visits.get(token) if isinstance(token, str) else None
            if visit is None:
                raise ChatError("locked")
            if touch:
                visit.seen = now
            return visit

    def ask(self, body: object = None) -> dict:
        """How to get in. ``salt`` is what a phone needs to make its secret again."""
        how = self.cfg.panel_private
        if how != "lock":
            return {"how": how}
        with self._lock:
            data = self._load()
        keys = [{"id": k["id"], "salt": k["salt"]} for k in data["keys"]]
        left = data["until"] - self._now()
        wait = round(left) if 0 < left <= WAIT_MOST_S else 0
        return {"how": how, "set": data["pin"] is not None, "keys": keys, "seconds": wait}

    def open(self, body: object) -> dict:
        body = body if isinstance(body, dict) else {}
        with self._lock:
            if self.cfg.panel_private == "lock":
                data = self._load()
                if data["pin"] is None:
                    # The first one in chooses it. Everybody here has the owner's sign-in.
                    self._save(data | {"pin": self._new_pin(body.get("new"))})
                elif "secret" in body:
                    mine = _secret(body["secret"])
                    if not any(hmac.compare_digest(mine, k["hash"]) for k in data["keys"]):
                        raise ChatError("wrong")
                else:
                    self._try_pin(data, body.get("pin"))
            return self._enter()

    def pin(self, body: object) -> dict:
        """Another PIN. The old one is asked for: an unlocked phone lying around is not enough.
        Phones with a fingerprint have to be set up again."""
        self._visit(body)
        with self._lock:
            data = self._load()
            if self.cfg.panel_private != "lock" or data["pin"] is None:
                raise ChatError("bad")
            made = self._new_pin(body.get("new"))
            self._try_pin(data, body.get("pin"))
            self._save(data | {"pin": made, "keys": []})
            self._visits = {t: v for t, v in self._visits.items() if t == body["token"]}
        return {}

    def key(self, body: object) -> dict:
        """This phone's fingerprint, from within."""
        self._visit(body)
        cid, salt = body.get("id"), body.get("salt")
        if not (isinstance(cid, str) and _CREDENTIAL.fullmatch(cid)):
            raise ChatError("bad")
        _secret(salt)  # 32 bytes too
        made = {"id": cid, "salt": salt, "hash": _secret(body.get("secret"))}
        with self._lock:
            data = self._load()
            if self.cfg.panel_private != "lock" or data["pin"] is None:
                raise ChatError("bad")
            others = [k for k in data["keys"] if k["id"] != cid]
            self._save(data | {"keys": [*others, made][-MAX_KEYS:]})
        return {}

    def lock(self, body: object) -> dict:
        token = body.get("token") if isinstance(body, dict) else None
        with self._lock:
            if isinstance(token, str):
                self._visits.pop(token, None)
        return {}

    def touch(self, body: object) -> dict:
        self._visit(body)
        return {}

    # --- the conversation ---------------------------------------------------------------

    def _as(self, visit: _Visit) -> SecretaryConfig:
        """Settings with which ``chat.py`` knows this conversation and no other."""
        return replace(
            self.cfg,
            panel_chat_session=visit.key,
            panel_cards=False,
            panel_voice=False,
            panel_speaker="",
            panel_characters="",
        )

    def send(self, body: object) -> dict:
        # The page repeats this by itself: that is not the owner being there.
        visit = self._visit(body, touch=False)
        return chat.send(
            self._as(visit), {k: body[k] for k in ("id", "text", "session") if k in body}
        )

    def stop(self, body: object) -> dict:
        visit = self._visit(body)
        return chat.stop(self._as(visit), {"run": body.get("run")})

    def follow(self, body: object, shown: int) -> Iterator[tuple[str, dict] | None]:
        """As ``chat.follow``, until the visit ends."""
        key = self._visit(body, touch=False).key
        # Inside: a word that comes after the end is not passed on.
        for item in chat.follow(self._as(_Visit(key, 0)), shown, False):
            try:
                if self._visit(body, touch=False).key != key:
                    return
            except ChatError:
                yield "locked", {}
                return
            yield item

    # --- the ones before ----------------------------------------------------------------

    @staticmethod
    def _name(row: dict) -> str:
        """What the phone calls a conversation; it never sees or sends the real name."""
        return hashlib.sha256(row["key"].encode()).hexdigest()[:24]

    def _rows(self, gw, more: dict | None = None) -> list[dict]:
        agent = private_chats._agent(self.cfg)
        found = private_chats.rows(gw.call, agent, more)
        return [r for r in reversed(found) if r.get("hasMessages") is not False]

    def past(self, body: object) -> dict:
        """The conversations before this one, the last used first."""
        visit = self._visit(body)
        with chat._gateway(self.cfg, STOP, 30.0) as gw:
            try:
                rows = self._rows(gw, {"includeLastMessage": True})
            except private_chats.PrivateChatsError:
                raise ChatError("refused") from None
        items = []
        for r in rows:
            used = private_chats._used(r)
            title = r.get("label") or r.get("lastMessagePreview")  # how it ended
            if r["key"] != visit.key:
                items.append(
                    {
                        "id": self._name(r),
                        "title": " ".join(title.split())[:80] if isinstance(title, str) else "",
                        "at": datetime.fromtimestamp(used / 1000, UTC).isoformat() if used else "",
                    }
                )
        return {"items": items[:MAX_LISTED], "more": len(items) > MAX_LISTED}

    def go(self, body: object) -> dict:
        """On with an earlier conversation; without ``id`` a new one."""
        visit = self._visit(body)
        key = self._new_key()
        if (name := body.get("id")) is not None:
            with chat._gateway(self.cfg, STOP, 30.0) as gw:
                try:
                    found = [r["key"] for r in self._rows(gw) if self._name(r) == name]
                except private_chats.PrivateChatsError:
                    raise ChatError("refused") from None
            if not found:
                raise ChatError("gone")
            key = found[0]
        with self._lock:
            visit.key = key
        return {}

    def forget(self, body: object) -> dict:
        """Deletes one conversation for good: ``id``, or without it the one that is open."""
        visit = self._visit(body)
        name = body.get("id")
        agent = private_chats._agent(self.cfg)
        with chat._gateway(self.cfg, STOP, 60.0) as gw:
            try:
                rows = private_chats.rows(gw.call, agent)
                mine = [r for r in rows if (r["key"] == visit.key if name is None
                                            else self._name(r) == name)]  # fmt: skip
                if name is not None and not mine:
                    raise ChatError("gone")
                for row in mine:
                    private_chats.forget(gw.call, agent, row)
                    if row["key"] == visit.key:
                        with self._lock:
                            visit.key = self._new_key()
            except (private_chats.PrivateChatsError, chat.Refused):
                raise ChatError("refused") from None
            # Files of long ago; what stays is taken by the daily look.
            with suppress(private_chats.PrivateChatsError, GatewayError):
                private_chats.sweep(gw.call, self.cfg, datetime.now(UTC))
        return {}
