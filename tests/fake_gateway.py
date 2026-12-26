"""A stand-in for the OpenClaw Gateway: real sockets and frames, made-up answers."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
from contextlib import suppress


def frame(op: int, data: bytes, fin: bool = True) -> bytes:
    n = len(data)
    head = bytes([(0x80 if fin else 0) | op])
    if n < 126:
        return head + bytes([n]) + data
    size = b"\x7e" + struct.pack(">H", n) if n < 65536 else b"\x7f" + struct.pack(">Q", n)
    return head + size + data


class FakeGateway:
    """Answers with ``answers[method]`` (a dict, or a function of the parameters). A dict
    with ``error`` is a refusal. ``calls`` keeps what was asked."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.answers: dict = {}
        self.files: dict[str, bytes] = {}  # path -> what a plain GET of it answers
        self.accept = True  # False: a wrong proof in the upgrade
        self.conns: list[socket.socket] = []
        self.sent = 0  # events so far; each carries its number, as the Gateway's do
        self._srv = socket.create_server(("127.0.0.1", 0))
        self.port = self._srv.getsockname()[1]
        threading.Thread(target=self._listen, daemon=True).start()

    def close(self) -> None:
        with suppress(OSError):
            self._srv.shutdown(socket.SHUT_RDWR)  # wakes the thread that waits in accept
        self._srv.close()
        self.drop()

    def drop(self) -> None:
        for c in self.conns:
            with suppress(OSError):
                c.shutdown(socket.SHUT_RDWR)
        self.conns.clear()

    def raw(self, data: bytes) -> None:
        for c in self.conns[:]:
            with suppress(OSError):  # one that has gone hears nothing, the others do
                c.sendall(data)

    def event(self, name: str, **payload: object) -> None:
        self.sent += 1
        m = {"type": "event", "event": name, "seq": self.sent, "payload": payload}
        self.raw(self._text(m))

    @staticmethod
    def _text(m: dict) -> bytes:
        return frame(1, json.dumps(m).encode())

    def _listen(self) -> None:
        while True:
            try:
                conn, _ = self._srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    def _serve(self, conn: socket.socket) -> None:
        fh = conn.makefile("rb")
        try:
            key = b""
            path = fh.readline().split(b" ")[1].decode()
            while (line := fh.readline().strip()) != b"":
                if line.lower().startswith(b"sec-websocket-key:"):
                    key = line.split(b":", 1)[1].strip()
            if not key:
                body = self.files.get(path)
                line = b"404 Not Found" if body is None else b"200 OK"
                size = str(len(body or b"")).encode()
                conn.sendall(b"HTTP/1.1 %s\r\nContent-Length: %s\r\n\r\n" % (line, size))
                conn.sendall(body or b"")
                return
            guid = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11" if self.accept else b"x"
            proof = base64.b64encode(hashlib.sha1(key + guid).digest())
            conn.sendall(
                b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\n"
                b"Connection: Upgrade\r\nSec-WebSocket-Accept: "
                + proof
                + b"\r\n\r\n"
                # In the same packet as the answer, as a fast server does.
                + self._text({"type": "event", "event": "connect.challenge", "payload": {}})
            )
            while True:
                op, data = self._read(fh)
                if op == 8:
                    return
                if op != 1:
                    self.calls.append((f"op{op}", {"data": data}))
                    continue
                m = json.loads(data)
                self.calls.append((m["method"], m["params"]))
                a = self.answers.get(m["method"], {})
                a = a(m["params"]) if callable(a) else a
                if a is None:
                    continue  # never answers
                res = {"type": "res", "id": m["id"], "ok": "error" not in a}
                if m["method"] == "connect":  # before the answer: the caller may act on it
                    self.conns.append(conn)
                conn.sendall(self._text(res | (a if "error" in a else {"payload": a})))
        except (OSError, ValueError, struct.error):
            pass
        finally:
            fh.close()
            conn.close()

    @staticmethod
    def _read(fh) -> tuple[int, bytes]:
        a, b = struct.unpack("BB", fh.read(2))
        assert b & 0x80, "a client must mask"
        n = b & 0x7F
        if n == 126:
            (n,) = struct.unpack(">H", fh.read(2))
        elif n == 127:
            (n,) = struct.unpack(">Q", fh.read(8))
        mask, data = fh.read(4), fh.read(n)
        return a & 0x0F, bytes(c ^ mask[i % 4] for i, c in enumerate(data))
