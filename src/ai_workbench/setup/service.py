"""Keep the background programs running, and start them again after a sign-in.

One program holds the others: doctor, the secretary's watcher and the panel (and OpenClaw's
Gateway where the system has no service for it). It holds a lock for life, so starting it
twice is harmless, and it stops when a file asks it to, which works the same everywhere.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from ai_workbench.doctor.system import kill_tree
from ai_workbench.filelock import locked
from ai_workbench.setup.layout import WINDOWS, Layout

NAME = "AI Workbench"
UNIT = "ai-workbench.service"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG_MAX = 5_000_000
LONG_RUN_S = 600.0  # ran this long: the next failure is a new one


def _lock(at: Layout) -> Path:
    return at.state / "setup" / "running"


def _stop_file(at: Layout) -> Path:
    return at.state / "setup" / "stop"


def programs(at: Layout, python: str, gateway_port: int = 0) -> dict[str, list[str]]:
    out = {
        "secretary": ["ai_workbench.secretary", "--config", str(at.secretary_toml), "watch"],
        "doctor": ["ai_workbench.doctor", "watch", "--config", str(at.doctor_toml)],
        "panel": ["ai_workbench.panel", "--config", str(at.secretary_toml)],
    }
    out = {name: [python, "-m", *args] for name, args in out.items()}
    if gateway_port:
        own = [str(at.openclaw), "gateway", "run", "--port", str(gateway_port)]
        out = {"gateway": own} | out
    return out


@dataclass
class _Child:
    cmd: list[str]
    log: Path
    proc: subprocess.Popen | None = None
    started: float = 0.0
    wait_s: float = 0.0
    again_at: float = field(default=0.0)

    def start(self) -> None:
        self.log.parent.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(OSError):
            if self.log.stat().st_size > LOG_MAX:
                self.log.replace(self.log.with_suffix(".old.log"))
        with self.log.open("ab") as out:
            self.proc = subprocess.Popen(  # noqa: S603 - our own programs
                self.cmd,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=subprocess.STDOUT,
                creationflags=_QUIET,
            )
        self.started = time.monotonic()

    def look(self) -> None:
        """Start it, or start it again: at once, then after 5 s, 10 s ... 5 min."""
        now = time.monotonic()
        if self.proc is not None:
            if self.proc.poll() is None:
                return
            self.wait_s = 0 if now - self.started > LONG_RUN_S else min(self.wait_s * 2 or 5, 300)
            self.again_at, self.proc = now + self.wait_s, None
        if now >= self.again_at:
            try:
                self.start()
            except OSError:
                self.wait_s = min(self.wait_s * 2 or 5, 300)
                self.again_at = now + self.wait_s

    def stop(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            return
        if not WINDOWS:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(20)
                return
        kill_tree(self.proc)


def serve(at: Layout, python: str, gateway_port: int = 0, poll_s: float = 1.0) -> bool:
    """Run until asked to stop. False: another one is already running."""
    import signal

    def leave(*_: object) -> None:
        raise KeyboardInterrupt

    with contextlib.suppress(ValueError):  # not the main thread (tests)
        signal.signal(signal.SIGTERM, leave)
    children = [
        _Child(cmd, at.root / "logs" / f"{name}.log")
        for name, cmd in programs(at, python, gateway_port).items()
    ]
    try:
        with locked(_lock(at), 1.0):
            _stop_file(at).unlink(missing_ok=True)
            try:
                while not _stop_file(at).exists():
                    for child in children:
                        child.look()
                    time.sleep(poll_s)
            except KeyboardInterrupt:
                pass
            finally:
                for child in children:
                    child.stop()
                _stop_file(at).unlink(missing_ok=True)
    except TimeoutError:
        return False
    return True


def running(at: Layout) -> bool:
    try:
        with locked(_lock(at), 0.2):
            return False
    except TimeoutError:
        return True


def stop(at: Layout, wait_s: float = 90.0) -> bool:
    """Ask it to stop and wait. True when nothing runs any more."""
    end = time.monotonic() + wait_s
    while running(at):
        if time.monotonic() > end:
            return False
        _stop_file(at).touch()
        time.sleep(0.5)
    return True


def command(at: Layout, python: str, gateway_port: int = 0) -> list[str]:
    quiet = Path(python).with_name("pythonw.exe")
    exe = str(quiet) if WINDOWS and quiet.exists() else python
    out = [exe, "-m", "ai_workbench.setup", "--root", str(at.root), "start"]
    return [*out, "--gateway-port", str(gateway_port)] if gateway_port else out


def start(at: Layout, python: str, gateway_port: int = 0) -> None:
    """Start it apart from this program, so that closing setup does not stop it."""
    if systemd() and _unit_file().is_file():
        subprocess.run(["systemctl", "--user", "restart", UNIT], check=False)  # noqa: S603,S607
        return
    flags = 0
    if WINDOWS:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - our own program
        command(at, python, gateway_port),
        cwd=str(at.root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        start_new_session=not WINDOWS,
    )


# --- after a sign-in ----------------------------------------------------------------------


def systemd() -> bool:
    """Whether this Linux computer runs services for the user."""
    if WINDOWS or not sys.platform.startswith("linux"):
        return False
    try:
        res = subprocess.run(  # noqa: S603
            ["systemctl", "--user", "show-environment"],  # noqa: S607
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return res.returncode == 0


def _unit_file() -> Path:
    home = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(home) / "systemd" / "user" / UNIT


def _quoted(args: list[str]) -> str:
    """For systemd: quoted, and % is its own sign."""
    return " ".join(
        '"' + a.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%") + '"' for a in args
    )


def _unit(at: Layout, python: str) -> str:
    return (
        f"[Unit]\nDescription={NAME}\n\n[Service]\nExecStart={_quoted(command(at, python))}\n"
        "Restart=on-failure\nRestartSec=30\nTimeoutStopSec=90\n\n[Install]\nWantedBy=default.target\n"
    )


def autostarts(at: Layout, python: str) -> bool:
    if WINDOWS:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
                return winreg.QueryValueEx(key, NAME)[0] == subprocess.list2cmdline(
                    command(at, python)
                )
        except OSError:
            return False
    try:
        return _unit_file().read_text("utf-8") == _unit(at, python)
    except OSError:
        return False


def set_autostart(at: Layout, python: str) -> None:
    if WINDOWS:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            line = subprocess.list2cmdline(command(at, python))
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, line)
        return
    _unit_file().parent.mkdir(parents=True, exist_ok=True)
    _unit_file().write_text(_unit(at, python), encoding="utf-8")
    for args in (["daemon-reload"], ["enable", UNIT]):
        subprocess.run(["systemctl", "--user", *args], check=False, capture_output=True)  # noqa: S603,S607


def clear_autostart() -> None:
    if WINDOWS:
        import winreg

        with (
            contextlib.suppress(OSError),
            winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key,
        ):
            winreg.DeleteValue(key, NAME)
        return
    if _unit_file().is_file():
        subprocess.run(  # noqa: S603
            ["systemctl", "--user", "disable", UNIT],  # noqa: S607
            check=False,
            capture_output=True,
        )
        _unit_file().unlink()
