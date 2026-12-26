"""The panel on the owner's phone, through their own Tailscale (docs/panel.md).

Tailscale belongs to the whole computer and may already be in use for something else: an
address somebody else set up is never replaced, we take the next free port.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from ai_workbench.doctor.system import System, kill_tree
from ai_workbench.setup.layout import WINDOWS

PORTS = (8443, 8444, 8445, 10000)
_QUIET = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_ASKS = re.compile(r"https://login\.tailscale\.com/[A-Za-z0-9/?=&_.%-]+")


@dataclass(frozen=True)
class Phone:
    state: str  # missing | off | login | consent | failed | ready
    link: str = ""  # consent: the page of Tailscale to agree on
    login: str = ""
    name: str = ""
    port: int = 0


def program() -> str | None:
    usual = r"C:\Program Files\Tailscale\tailscale.exe"
    return shutil.which("tailscale") or (usual if WINDOWS and Path(usual).is_file() else None)


def _json(system: System, *cmd: str) -> dict | None:
    res = system.run(list(cmd), 30)
    try:
        data = json.loads(res.out or "{}")
    except ValueError:
        return None
    return data if res.rc == 0 and isinstance(data, dict) else None


def _served(config: dict, name: str) -> dict[int, str]:
    """Port -> where it leads, "" when it is something else than one address."""
    out = {int(port): "" for port in config.get("TCP") or {}}
    for host, site in (config.get("Web") or {}).items():
        where, _, port = host.rpartition(":")
        ways = (site or {}).get("Handlers") or {}
        if where.lower() == name.lower() and list(ways) == ["/"]:
            out[int(port)] = str((ways["/"] or {}).get("Proxy") or "")
    return out


def spoken_for(system: System, exe: str | None) -> set[int]:
    """Ports on this computer that Tailscale already leads to. What listens there may just be
    stopped, and somebody opens it from their phone."""
    config = _json(system, exe, "serve", "status", "--json") if exe else None
    ways = [
        way
        for site in ((config or {}).get("Web") or {}).values()
        for way in ((site or {}).get("Handlers") or {}).values()
    ]
    found = (re.search(r":(\d+)(?:/|$)", str((way or {}).get("Proxy") or "")) for way in ways)
    return {int(port[1]) for port in found if port}


def _serve(exe: str, port: int, panel: str, wait_s: float) -> str:
    """Bring ``port`` to the panel. Returns what it said; it waits for ever when the owner
    has to agree first."""
    with tempfile.TemporaryFile() as said:
        proc = subprocess.Popen(  # noqa: S603
            [exe, "serve", "--bg", f"--https={port}", panel],
            stdin=subprocess.DEVNULL,
            stdout=said,
            stderr=subprocess.STDOUT,
            creationflags=_QUIET,
        )
        end = time.monotonic() + wait_s
        while proc.poll() is None and time.monotonic() < end:
            time.sleep(0.2)
        if proc.poll() is None:
            kill_tree(proc)
        said.seek(0)
        return said.read().decode("utf-8", "replace")


def look(system: System, exe: str | None, panel: str, wait_s: float = 20.0) -> Phone:
    """What is missing, and nothing else: with everything there, the address is set up.
    ``panel`` is the address on this computer."""
    if not exe:
        return Phone("missing")
    status = _json(system, exe, "status", "--json") or {}
    if status.get("BackendState") == "NeedsLogin":
        return Phone("login")
    if status.get("BackendState") != "Running":
        return Phone("off")
    me = status.get("Self") or {}
    name = str(me.get("DNSName") or "").rstrip(".")
    user = (status.get("User") or {}).get(str(me.get("UserID"))) or {}
    login = str(user.get("LoginName") or "")
    if not name or not login or login == "tagged-devices":
        return Phone("failed")  # a server's sign-in, not a person's: nobody could open it
    for turn in range(2):
        config = _json(system, exe, "serve", "status", "--json")
        if config is None:
            return Phone("failed")
        ports = _served(config, name)
        mine = next((p for p, to in ports.items() if to.rstrip("/") == panel), 0)
        if mine:
            return Phone("ready", login=login, name=name, port=mine)
        if turn:
            break
        port = next((p for p in PORTS if p not in ports), 0)
        if not port:
            return Phone("failed")
        if asks := _ASKS.search(_serve(exe, port, panel, wait_s)):
            return Phone("consent", link=asks[0])
    return Phone("failed")


def stop(system: System, exe: str, name: str, port: int, panel: str) -> bool:
    """Take our address away, unless something else is behind it by now. False: could not."""
    config = _json(system, exe, "serve", "status", "--json")
    if config is None:
        return False
    if _served(config, name).get(port, "").rstrip("/") != panel:
        return True
    return system.run([exe, "serve", f"--https={port}", "off"], 30).rc == 0


def sign_in(exe: str) -> list[str]:
    """In a window of its own; Linux asks for the administrator's password there."""
    if WINDOWS:
        return [exe, "login"]
    import getpass

    return ["sudo", exe, "up", f"--operator={getpass.getuser()}"]
