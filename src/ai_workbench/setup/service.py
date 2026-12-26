"""Keep the background programs running, and start them again after a sign-in.

One program holds the others: OpenClaw's Gateway, the secretary's watcher, doctor and the
panel. OpenClaw's own Windows service is not used: it cannot start from a folder whose name
the console's code page does not have, such as a Chinese name on an English Windows (seen in
CI, 2026.12.10). It holds a lock for life, so starting it
twice is harmless, and it stops when a file asks it to, which works the same everywhere.
"""

from __future__ import annotations

import contextlib
import getpass
import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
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


def programs(at: Layout, python: str) -> dict[str, list[str]]:
    ours = {
        "secretary": ["ai_workbench.secretary", "--config", str(at.secretary_toml), "watch"],
        "doctor": ["ai_workbench.doctor", "watch", "--config", str(at.doctor_toml)],
        "panel": ["ai_workbench.panel", "--config", str(at.secretary_toml)],
    }
    gateway = [str(at.node), str(at.openclaw_package / "openclaw.mjs"), "gateway", "run"]
    return {"gateway": gateway} | {name: [python, "-m", *args] for name, args in ours.items()}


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
                # we hold it: it must not hand itself over to a child that we do not know
                env=os.environ | {"OPENCLAW_NO_RESPAWN": "1"},
                preexec_fn=_die_with_parent if sys.platform == "linux" else None,  # noqa: PLW1509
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

    def restart(self) -> None:
        self.stop()
        self.proc, self.wait_s, self.again_at = None, 0.0, 0.0

    def stop(self) -> None:
        if self.proc is None or self.proc.poll() is not None:
            return
        if not WINDOWS:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(20)
                return
        kill_tree(self.proc)


def end_together() -> object:
    """What we start ends with us, also when we are killed: otherwise the next start would
    find the old ones still there. Returns what has to stay open."""
    if not WINDOWS:
        return None
    import ctypes
    from ctypes import wintypes

    class Limits(ctypes.Structure):  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION
        _fields_ = (
            ("times", ctypes.c_int64 * 2),
            ("flags", wintypes.DWORD),
            ("working_set", ctypes.c_size_t * 2),
            ("processes", wintypes.DWORD),
            ("affinity", ctypes.c_size_t),
            ("classes", wintypes.DWORD * 2),
            ("io", ctypes.c_uint64 * 6),
            ("memory", ctypes.c_size_t * 4),
        )

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    k32.SetInformationJobObject.argtypes = (
        *(wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD),
    )
    k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    job = k32.CreateJobObjectW(None, None)
    limits = Limits(flags=0x2000)  # KILL_ON_JOB_CLOSE
    if not (
        job
        and k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())
    ):
        print(f"no job object: {ctypes.get_last_error()}", file=sys.stderr)
    return job


def _die_with_parent() -> None:
    import ctypes
    import signal

    ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG


def serve(at: Layout, python: str, poll_s: float = 1.0) -> bool:
    """Run until asked to stop. False: another one is already running."""
    import signal

    def leave(*_: object) -> None:
        raise KeyboardInterrupt

    with contextlib.suppress(ValueError):  # not the main thread (tests)
        signal.signal(signal.SIGTERM, leave)
    children = {
        name: _Child(cmd, at.root / "logs" / f"{name}.log")
        for name, cmd in programs(at, python).items()
    }
    try:
        with locked(_lock(at), 1.0):
            _stop_file(at).unlink(missing_ok=True)
            try:
                while not _stop_file(at).exists():
                    for name, child in children.items():
                        asked = at.restart_file.with_name(f"restart-{name}")
                        if asked.exists():
                            asked.unlink(missing_ok=True)
                            child.restart()
                    for child in children.values():
                        child.look()
                    time.sleep(poll_s)
            except KeyboardInterrupt:
                pass
            finally:
                for child in children.values():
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


def command(at: Layout, python: str) -> list[str]:
    quiet = Path(python).with_name("pythonw.exe")
    exe = str(quiet) if WINDOWS and quiet.exists() else python
    return [exe, "-m", "ai_workbench.setup", "--root", str(at.root), "start"]


def start(at: Layout, python: str) -> None:
    """Start it apart from this program, so that closing setup does not stop it."""
    if systemd() and _unit_file().is_file():
        _systemctl("restart", UNIT)
        return
    flags = 0
    if WINDOWS:
        flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(  # noqa: S603 - our own program
        command(at, python),
        cwd=str(at.root),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=flags,
        start_new_session=not WINDOWS,
    )


# --- our own windows -------------------------------------------------------------------


def _windows(at: Layout) -> Path:
    return at.state / "setup" / "windows"


def _asked_to_close(at: Layout) -> int:
    try:
        return (_windows(at) / "close").stat().st_mtime_ns
    except FileNotFoundError:
        return 0


@contextlib.contextmanager
def window(at: Layout) -> Iterator[Callable[[], bool]]:
    """The setup page or a sign-in is open: an update has to wait for it. Gives a function
    that says whether it was asked to close."""
    before = _asked_to_close(at)
    with locked(_windows(at) / str(os.getpid()), 1.0):
        yield lambda: _asked_to_close(at) != before


def close_windows(at: Layout, wait_s: float = 60.0) -> bool:
    """Ask them to close and wait. A page closes when nothing is being installed any more, a
    sign-in only when its owner is done. True when none is left."""
    if not _windows(at).is_dir():
        return True
    (_windows(at) / "close").write_text(str(time.time_ns()), "utf-8")
    end = time.monotonic() + wait_s
    for lock in _windows(at).glob("*.lock"):
        try:
            with locked(lock.with_suffix(""), max(0.2, end - time.monotonic())):
                pass
        except TimeoutError:
            return False
        with contextlib.suppress(OSError):
            lock.unlink()
    return True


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


def can_autostart() -> bool:
    return WINDOWS or systemd()


def _systemctl(*args: str) -> bool:
    res = subprocess.run(  # noqa: S603
        ["systemctl", "--user", *args],  # noqa: S607
        capture_output=True,
        check=False,
    )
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
        same = _unit_file().read_text("utf-8") == _unit(at, python)
    except OSError:
        return False
    return same and _systemctl("is-enabled", UNIT)


def set_autostart(at: Layout, python: str) -> None:
    if WINDOWS:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            line = subprocess.list2cmdline(command(at, python))
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, line)
        return
    _unit_file().parent.mkdir(parents=True, exist_ok=True)
    _unit_file().write_text(_unit(at, python), encoding="utf-8")
    if not (_systemctl("daemon-reload") and _systemctl("enable", UNIT)):
        raise OSError("systemctl --user enable")
    screen = os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")
    # a server: nobody signs in, and what a user runs ends when their ssh does
    if not screen and not _lingers() and _linger("enable"):
        _linger_file().touch()


def stops_at_logout() -> bool:
    """A server where turning that on was refused: only an administrator can do it there."""
    if WINDOWS or os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"):
        return False
    return _unit_file().is_file() and not _lingers()


def _lingers() -> bool:
    return Path("/var/lib/systemd/linger", getpass.getuser()).exists()


def _linger(what: str) -> bool:
    with contextlib.suppress(OSError):
        cmd = ["loginctl", "--no-ask-password", f"{what}-linger"]
        return subprocess.run(cmd, capture_output=True, check=False).returncode == 0  # noqa: S603
    return False


def _linger_file() -> Path:
    """There when we turned it on, so that removing us turns it off again."""
    return _unit_file().with_suffix(".linger")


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
        _systemctl("disable", UNIT)
        _unit_file().unlink()
    if _linger_file().is_file() and _linger("disable"):
        _linger_file().unlink()
