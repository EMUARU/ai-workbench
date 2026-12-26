"""The part that stays: keeps the model ready, so a recording takes seconds, not a cold start.

Started by hear.py when it is needed and ends by itself after ``QUIT_S`` without work, or
when an update asks it to. It listens on a pipe of this computer only (no network port) and
asks for the key in HOME/ear.key. The graphics card is given back after ``CARD_S``; the model
then waits in memory.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import secrets
import sys
import tempfile
import threading
import time
from multiprocessing import AuthenticationError
from multiprocessing.connection import Client, Listener
from pathlib import Path

WINDOWS = sys.platform == "win32"
KIND = "AF_PIPE" if WINDOWS else "AF_UNIX"
CARD_S = 120.0
QUIT_S = 1800.0


def door(home: Path) -> str:
    """One for each installation: a file in HOME, where other users cannot put one, unless its
    path is longer than a socket's may be."""
    inside = home.resolve() / "ear.sock"
    if not WINDOWS and len(os.fsencode(inside)) <= 100:
        return str(inside)
    name = "ai-workbench-ear-" + hashlib.sha256(os.fsencode(home.resolve())).hexdigest()[:16]
    return rf"\\.\pipe\{name}" if WINDOWS else str(Path(tempfile.gettempdir(), name))


def key(home: Path) -> bytes:
    file = home / "ear.key"
    with contextlib.suppress(FileExistsError):
        fd = os.open(file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(secrets.token_hex(32).encode())
    return file.read_bytes()


def call(home: Path, asked: dict) -> dict | None:
    """What the ear answers; None when there is none."""
    try:
        with Client(door(home), KIND, authkey=key(home)) as conn:
            conn.send_bytes(json.dumps(asked).encode())
            return json.loads(conn.recv_bytes())
    except AuthenticationError:
        return {"error": "key"}
    except (OSError, EOFError):
        return None


def stop(home: Path, wait_s: float = 15.0) -> bool:
    """Ask it to end and wait. True when none is left."""
    end = time.monotonic() + wait_s
    while (home / "ear.key").is_file() and call(home, {"quit": True}) is not None:
        if time.monotonic() > end:
            return False
        time.sleep(0.2)
    return True


class Ear:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.lock = threading.Lock()
        self.model = None
        self.device = ""
        self.on_card = False
        self.used = time.monotonic()

    def ready(self) -> None:
        import hear

        if self.model is None:
            self.model, self.device = hear.load(self.home)
            self.on_card = self.device == "cuda"
        elif self.device == "cuda" and not self.on_card:
            try:
                self.model.model.load_model()
                self.on_card = True
            except RuntimeError:  # the card is full now: use the processor this time
                self.model, self.device = hear.load(self.home, ("cpu", "int8"))

    def listen(self, path: str) -> dict:
        import hear

        with self.lock:
            self.used = time.monotonic()
            try:
                self.ready()
                text = hear.words(self.model, hear.sound(path))
                return {"text": text, "device": self.device}
            except Exception as exc:  # noqa: BLE001 - the caller then tries by itself
                self.model, self.on_card = None, False
                return {"error": f"{type(exc).__name__}: {exc}"}
            finally:
                self.used = time.monotonic()

    def leave(self) -> None:
        if not WINDOWS:
            Path(door(self.home)).unlink(missing_ok=True)
        os._exit(0)

    def rest(self) -> None:
        while True:
            time.sleep(5)
            idle = time.monotonic() - self.used
            if idle > QUIT_S and self.lock.acquire(blocking=False):
                self.leave()
            if idle > CARD_S and self.lock.acquire(blocking=False):
                try:
                    if self.on_card:
                        self.model.model.unload_model(to_cpu=True)
                        self.on_card = False
                finally:
                    self.lock.release()


def serve(ear: Ear, conn) -> None:
    try:
        with conn:
            asked = json.loads(conn.recv_bytes(10_000))
            if asked.get("quit"):
                conn.send_bytes(b"{}")
                ear.leave()
            if asked.get("ping"):
                conn.send_bytes(b"{}")
                return
            conn.send_bytes(json.dumps(ear.listen(str(asked["path"]))).encode())
    except (OSError, EOFError, ValueError, KeyError, TypeError, AttributeError):
        pass


def open_door(home: Path) -> Listener | None:
    """None when another one is open."""
    where = door(home)
    if not WINDOWS and Path(where).exists():
        if call(home, {"ping": True}) is not None:
            return None
        with contextlib.suppress(OSError):
            Path(where).unlink(missing_ok=True)  # left by one that was killed
    try:
        return Listener(where, KIND, authkey=key(home))
    except OSError:
        return None


def main() -> int:
    home = Path(sys.argv[1])
    listener = open_door(home)
    if listener is None:
        return 0
    ear = Ear(home)
    threading.Thread(target=ear.rest, daemon=True).start()
    while True:
        try:
            conn = listener.accept()
        except Exception:  # noqa: BLE001,S112 - a wrong key or a caller that left
            continue
        threading.Thread(target=serve, args=(ear, conn), daemon=True).start()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.exit(main())
