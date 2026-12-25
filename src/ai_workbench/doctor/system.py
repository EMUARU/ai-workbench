"""Side effects behind one small interface, so checks and repairs are testable."""

from __future__ import annotations

import contextlib
import shutil
import subprocess  # noqa: S404 - commands are fixed lists from the config, never a shell string
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

# Under pythonw (no console) every child .cmd would open its own console window.
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


@dataclass(frozen=True)
class CmdResult:
    rc: int  # -1: command not found, -2: timed out
    out: str = ""
    err: str = ""
    elapsed_s: float = 0.0

    @property
    def missing(self) -> bool:
        return self.rc == -1

    @property
    def timed_out(self) -> bool:
        return self.rc == -2


@dataclass(frozen=True)
class HttpResult:
    status: int | None  # None: no connection (refused, reset, timeout)
    elapsed_s: float
    error: str = ""


class System(Protocol):
    def run(self, cmd: list[str], timeout_s: float, cwd: str | None = None) -> CmdResult: ...
    def launch(self, cmd: list[str]) -> CmdResult: ...
    def http_get(self, url: str, timeout_s: float) -> HttpResult: ...
    def disk_free_gb(self, path: str) -> float | None: ...
    def clean_old_files(self, directory: str, min_age_days: float) -> int: ...
    def now(self) -> datetime: ...
    def monotonic(self) -> float: ...
    def sleep(self, seconds: float) -> None: ...


def kill_tree(proc: subprocess.Popen) -> None:
    """Stop a timed-out command and everything it started.

    ``openclaw.cmd`` runs node under cmd.exe; killing only cmd.exe left a
    ``doctor --fix`` node process running with the Gateway stopped (2026-12-11).
    """
    if sys.platform == "win32":
        subprocess.run(  # noqa: S603
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],  # noqa: S607
            capture_output=True,
            check=False,
            creationflags=NO_WINDOW,
        )
    proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.communicate(timeout=10)


class RealSystem:
    """The real machine."""

    def run(self, cmd: list[str], timeout_s: float, cwd: str | None = None) -> CmdResult:
        local = Path(cwd or ".") / cmd[0]
        if cwd and not Path(cmd[0]).is_absolute() and ("/" in cmd[0] or "\\" in cmd[0]):
            # a relative path with a folder means the task folder's program, never the
            # one next to wherever this process was started (GPT review Q1)
            exe = str(local.resolve()) if local.exists() else None
        else:
            exe = shutil.which(cmd[0]) or (str(local) if local.exists() else None)
        if exe is None:
            return CmdResult(-1, err=f"not found: {cmd[0]}")
        start = time.monotonic()
        try:
            proc = subprocess.Popen(  # noqa: S603
                [exe, *cmd[1:]],
                cwd=cwd,
                stdin=subprocess.DEVNULL,  # nobody is there to answer a question
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=NO_WINDOW,
            )
        except OSError as exc:
            return CmdResult(-1, err=str(exc))
        try:
            out, err = proc.communicate(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            kill_tree(proc)
            return CmdResult(-2, err="timed out", elapsed_s=time.monotonic() - start)
        return CmdResult(proc.returncode, out, err, time.monotonic() - start)

    def launch(self, cmd: list[str]) -> CmdResult:
        """Start a long-running command without a window and do not wait for it."""
        try:
            subprocess.Popen(  # noqa: S603
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
        except OSError as exc:
            return CmdResult(-1, err=str(exc))
        return CmdResult(0)

    def http_get(self, url: str, timeout_s: float) -> HttpResult:
        if not url.startswith(("http://127.0.0.1", "http://localhost")):
            raise ValueError("doctor only probes the local gateway")
        start = time.monotonic()
        try:
            with urllib.request.urlopen(url, timeout=timeout_s) as resp:  # noqa: S310
                return HttpResult(resp.status, time.monotonic() - start)
        except urllib.error.HTTPError as exc:
            return HttpResult(exc.code, time.monotonic() - start)
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            return HttpResult(None, time.monotonic() - start, str(exc))

    def disk_free_gb(self, path: str) -> float | None:
        try:
            return shutil.disk_usage(path).free / 1024**3
        except OSError:
            return None

    def clean_old_files(self, directory: str, min_age_days: float) -> int:
        root = Path(directory)
        if not root.is_dir():
            return 0
        cutoff = time.time() - min_age_days * 86400
        removed = 0
        for item in root.rglob("*"):
            try:
                if item.is_file() and not item.is_symlink() and item.stat().st_mtime < cutoff:
                    item.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)
