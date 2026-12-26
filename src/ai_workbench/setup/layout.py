"""Where everything goes. One folder, plus an OpenClaw profile of our own."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

WINDOWS = sys.platform == "win32"
PROFILE = "ai-workbench"  # never the default profile: that one may be somebody's already
APP_NAME = "AI Workbench 設定"  # what the Start menu says; doctor sends people there
FORBIDDEN = '%"!^&<>|$`\n\r'  # cmd.exe, sh or OpenClaw's settings would read these as code


def console_python() -> str:
    """The setup page runs without a window (pythonw). What it writes down is for programs
    whose words somebody reads, and a sign-in needs a window."""
    exe = sys.executable
    return exe[: -len("pythonw.exe")] + "python.exe" if exe.lower().endswith("pythonw.exe") else exe


def default_root() -> Path:
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local", "AIWorkbench")
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share", "ai-workbench")


@dataclass(frozen=True)
class Layout:
    root: Path

    def __post_init__(self) -> None:
        if not self.root.is_absolute() or self.root == Path(self.root.anchor):
            raise ValueError("安裝資料夾要寫完整路徑，也不能是整個磁碟")
        if bad := set(str(self.root)) & set(FORBIDDEN):
            raise ValueError(f"安裝資料夾的名稱不能有 {' '.join(sorted(bad))}")

    # programs: replaced by an update
    @property
    def bin(self) -> Path:
        return self.root / "app" / "bin"

    @property
    def node_home(self) -> Path:
        return self.root / "runtime" / "node"

    @property
    def npm(self) -> Path:
        return self.root / "runtime" / "npm"

    @property
    def node(self) -> Path:
        return self.node_home / ("node.exe" if WINDOWS else "bin/node")

    @property
    def npm_cli(self) -> Path:
        lib = "node_modules" if WINDOWS else "lib/node_modules"
        return self.node_home / lib / "npm/bin/npm-cli.js"

    @property
    def npm_bin(self) -> Path:
        return self.npm if WINDOWS else self.npm / "bin"

    @property
    def openclaw_package(self) -> Path:
        return self.npm / ("node_modules" if WINDOWS else "lib/node_modules") / "openclaw"

    @property
    def voice(self) -> Path:
        """Dictation: a Python of its own and the model."""
        return self.root / "runtime" / "voice"

    @property
    def voice_python(self) -> Path:
        return self.voice / "venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")

    def command(self, name: str) -> Path:
        return self.bin / (f"{name}.cmd" if WINDOWS else name)

    @property
    def openclaw(self) -> Path:
        return self.command("openclaw")

    # the owner's: an update and an uninstall leave these alone
    @property
    def config(self) -> Path:
        return self.root / "data" / "config"

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def restart_file(self) -> Path:
        """Touched by doctor: start the Gateway again."""
        return self.state / "setup" / "restart-gateway"

    @property
    def secretary_toml(self) -> Path:
        return self.config / "secretary.toml"

    @property
    def doctor_toml(self) -> Path:
        return self.config / "doctor.toml"

    @property
    def router_toml(self) -> Path:
        return self.config / "router.toml"

    @property
    def cards(self) -> Path:
        return self.data / "secretary" / "cards.json"

    @property
    def hints(self) -> Path:
        return self.state / "secretary" / "route-hints.json"

    @property
    def skill_reviews(self) -> Path:
        return self.data / "skill-reviews"

    def workspace(self, agent: str) -> Path:
        return self.root / "workspaces" / {"main": "general"}.get(agent, agent)

    def facts(self, agent: str) -> Path:
        return self.workspace(agent) / "facts" / "facts.md"

    # OpenClaw's own folder for our profile
    @property
    def openclaw_home(self) -> Path:
        return Path.home() / f".openclaw-{PROFILE}"

    @property
    def openclaw_json(self) -> Path:
        return self.openclaw_home / "openclaw.json"
