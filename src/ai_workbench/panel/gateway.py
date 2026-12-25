"""One connection to the OpenClaw Gateway on this machine, with the standard library only.

WebSocket (RFC 6455) text frames carrying Gateway protocol 4. It connects as the local
backend client, the one kind that the shared token admits without pairing a device, and
only over 127.0.0.1 (OpenClaw docs, gateway/protocol/handshake.md and auth.md, 2026.12.17).
It asks for reading and writing chats; ``STOP`` is for ending an answer that another
connection started, which the Gateway allows to an admin only.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import struct
import time
from collections import deque
from contextlib import suppress
from typing import Any

PROTOCOL = 4
SCOPES = ("operator.read", "operator.write")
STOP = (*SCOPES, "operator.admin")
MAX_MESSAGE = 32 * 1024 * 1024  # the Gateway's own frame limit is 25 MiB
_ACCEPT = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_TEXT, _CLOSE, _PING, _PONG = 1, 8, 9, 10


class GatewayError(Exception):
    """The Gateway cannot be reached or stopped answering."""


class Refused(GatewayError):
    """The Gateway answered no. ``code`` and ``reason`` are its own words for programs."""

    def __init__(self, error: object) -> None:
        e = error if isinstance(error, dict) else {}
        details = e.get("details") if isinstance(e.get("details"), dict) else {}
        self.code = str(e.get("code") or "")
        self.reason = str(details.get("reason") or details.get("code") or "")
        # One refusal says so only in words: "session changed before chat.send; retry ..."
        self.retryable = e.get("retryable") is True or "retry the request" in str(e.get("message"))
        super().__init__(f"{self.code} {self.reason}".strip() or "refused")


class Gateway:
    """``with Gateway(port, token) as gw: gw.call(...)``. Not for use from two threads."""

    def __init__(
        self, port: int, token: str, scopes: tuple[str, ...] = SCOPES, wait_s: float = 10.0
    ) -> None:
        self.port, self._token, self._scopes, self.wait_s = port, token, scopes, wait_s
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self._parts = bytearray()  # of a message that came in several frames
        self._events: deque[dict] = deque()
        self._next = 0

    def __enter__(self) -> Gateway:
        try:
            self._sock = socket.create_connection(("127.0.0.1", self.port), self.wait_s)
            self._upgrade()
            self._hello()
        except OSError as exc:
            self.close()
            raise GatewayError(type(exc).__name__) from exc
        except BaseException:
            self.close()
            raise
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        if self._sock is not None:
            with suppress(GatewayError):
                self._send(_CLOSE, b"\x03\xe8")
            self._sock.close()
            self._sock = None

    # --- the protocol -------------------------------------------------------------------

    def _hello(self) -> None:
        end = time.monotonic() + self.wait_s
        while self._message(end).get("event") != "connect.challenge":
            pass
        client = {
            "id": "gateway-client",
            "version": "1",
            "platform": "panel",
            "mode": "backend",
        }
        self.call(
            "connect",
            {
                "minProtocol": PROTOCOL,
                "maxProtocol": PROTOCOL,
                "client": client,
                "role": "operator",
                "scopes": list(self._scopes),
                # Without it every conversation's words are sent here, the private ones too.
                "caps": ["session-scoped-events"],
                "auth": {"token": self._token},
            },
        )

    def call(self, method: str, params: dict[str, Any]) -> dict:
        """The answer to one request. Events that arrive meanwhile wait in ``event``."""
        self._next += 1
        rid = str(self._next)
        frame = {"type": "req", "id": rid, "method": method, "params": params}
        self._send(_TEXT, json.dumps(frame, ensure_ascii=False).encode())
        end = time.monotonic() + self.wait_s
        while True:
            try:
                m = self._message(end)
            except TimeoutError:
                raise GatewayError("no answer") from None
            if m.get("type") == "event":
                self._events.append(m)
            elif m.get("type") == "res" and m.get("id") == rid:
                if m.get("ok") is not True:
                    raise Refused(m.get("error"))
                payload = m.get("payload")
                return payload if isinstance(payload, dict) else {}

    def event(self, wait_s: float) -> dict | None:
        """The next event, or None when none came in ``wait_s``."""
        if self._events:
            return self._events.popleft()
        end = time.monotonic() + wait_s
        while True:
            try:
                m = self._message(end)
            except TimeoutError:
                return None
            if m.get("type") == "event":
                return m

    # --- WebSocket ------------------------------------------------------------------------

    def _upgrade(self) -> None:
        key = base64.b64encode(os.urandom(16))
        self._sock.sendall(
            b"GET / HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nUpgrade: websocket\r\n"
            b"Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: %s\r\n\r\n"
            % (self.port, key)
        )
        end = time.monotonic() + self.wait_s
        while (cut := self._buf.find(b"\r\n\r\n")) < 0:
            if len(self._buf) > 65536:
                raise GatewayError("not a Gateway")
            self._read(end)
        head = bytes(self._buf[:cut]).decode("latin-1").split("\r\n")
        del self._buf[: cut + 4]
        fields = {k.strip().lower(): v.strip() for k, _, v in (x.partition(":") for x in head[1:])}
        proof = base64.b64encode(hashlib.sha1(key + _ACCEPT, usedforsecurity=False).digest())
        if " 101 " not in head[0] + " " or fields.get("sec-websocket-accept") != proof.decode():
            raise GatewayError("not a Gateway")

    def _send(self, op: int, data: bytes) -> None:
        n = len(data)
        size = bytes([0x80 | n]) if n < 126 else (
            b"\xfe" + struct.pack(">H", n) if n < 65536 else b"\xff" + struct.pack(">Q", n)
        )  # fmt: skip
        mask = os.urandom(4)
        pad = (mask * (n // 4 + 1))[:n]
        body = (int.from_bytes(data) ^ int.from_bytes(pad)).to_bytes(n)
        try:
            self._sock.settimeout(self.wait_s)
            self._sock.sendall(bytes([0x80 | op]) + size + mask + body)
        except OSError as exc:
            raise GatewayError(type(exc).__name__) from exc

    def _read(self, end: float) -> None:
        """Add what has arrived to the buffer. TimeoutError leaves the buffer whole, so a
        frame that was half here can be finished by the next call."""
        left = end - time.monotonic()
        if left <= 0:
            raise TimeoutError
        self._sock.settimeout(left)
        try:
            data = self._sock.recv(65536)
        except TimeoutError:
            raise
        except OSError as exc:
            raise GatewayError(type(exc).__name__) from exc
        if not data:
            raise GatewayError("closed")
        self._buf += data

    def _frame(self, end: float) -> tuple[bool, int, bytes]:
        while True:
            b = self._buf
            if len(b) >= 2:
                size, at = b[1] & 0x7F, 2
                if size >= 126:
                    at = 4 if size == 126 else 10
                    size = int.from_bytes(b[2:at]) if len(b) >= at else 0
                if size + len(self._parts) > MAX_MESSAGE:
                    raise GatewayError("message too large")
                if b[0] & 0x70 or b[1] & 0x80:  # compressed or masked: never agreed to
                    raise GatewayError("bad frame")
                if len(b) >= at + size:
                    fin, op, data = bool(b[0] & 0x80), b[0] & 0x0F, bytes(b[at : at + size])
                    del b[: at + size]
                    return fin, op, data
            self._read(end)

    def _message(self, end: float) -> dict:
        while True:
            fin, op, data = self._frame(end)
            if op == _PING:
                self._send(_PONG, data)
            elif op == _CLOSE:
                raise GatewayError("closed")
            elif op in (0, _TEXT):
                self._parts += data
                if fin:
                    text = bytes(self._parts)
                    self._parts.clear()
                    try:
                        m = json.loads(text)
                    except ValueError as exc:
                        raise GatewayError("bad message") from exc
                    if isinstance(m, dict):
                        return m
