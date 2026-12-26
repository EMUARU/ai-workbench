"""Doctor settings, read from a TOML file (template: config/templates/doctor.example.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class DoctorConfig:
    openclaw: str = "openclaw"
    tailscale: str = "tailscale"
    gh: str = "gh"
    winget: str = "winget"
    state_dir: str = "doctor-state"
    incident_dir: str = "incidents"
    gh_login_script: str = ""  # a script that opens GitHub's sign-in; empty: name the command

    # secretary.toml: keep the secretary's background watcher running. Empty: do not check.
    secretary_config: str = ""

    # Skill folders to compare with the record of read skills (docs/skills.md). Empty: do not check.
    skill_dirs: list[str] = field(default_factory=list)
    skills_home: str = ""

    gateway_url: str = "http://127.0.0.1:18789"
    slow_s: float = 5.0
    timeout_s: float = 20.0
    cli_timeout_s: float = 150.0  # openclaw models status takes ~30 s on the laptop
    startup_grace_s: float = 180.0
    # After login the Gateway's own Startup item boots it; on the laptop that took minutes.
    # watch waits up to this long before its first round instead of starting a second one.
    boot_grace_s: float = 900.0
    # OpenClaw's hidden Startup script ("OpenClaw Gateway.vbs"). Empty: use the CLI, which
    # starts a supervisor without a console, so every Gateway it spawns opens a window.
    gateway_launcher: str = ""
    # The setup program runs the Gateway itself (docs/setup.md): touching this file asks it to
    # start the Gateway again. Empty: OpenClaw's own service or launcher does it.
    gateway_restart_file: str = ""
    max_restarts_per_hour: int = 3
    degraded_before_restart: int = 2
    # openclaw doctor --fix stops the Gateway and on the laptop never finished (2026-12-11:
    # Gateway down 20 min). Off by default: escalate to the owner instead.
    allow_doctor_fix: bool = False

    check_tailscale: bool = True  # False: used on this computer only, no phone
    check_tailscale_serve: bool = True
    check_gh: bool = True
    check_model_auth: bool = True

    disk_paths: list[str] = field(default_factory=lambda: [Path.home().anchor])
    disk_warn_gb: float = 10.0
    disk_fail_gb: float = 3.0
    cleanup_dirs: list[str] = field(default_factory=list)
    cleanup_min_age_days: float = 1.0

    notify_openclaw: bool = True
    notify_toast: bool = True
    notify_session_key: str = ""  # empty: the agent's main session
    renotify_hours: float = 6.0

    incident_git_commit: bool = False
    incident_git_push: bool = False
    git: str = "git"

    interval_s: float = 300.0
    # `openclaw models status` keeps a laptop busy for ~30 s. In every round it stood in the
    # way of the owner's own chat (#63), so while the sign-in is fine it is asked this rarely.
    model_auth_every_min: float = 120.0

    # Name of the setup program, when this was installed with it (docs/setup.md). What
    # doctor cannot repair is then sent there. Empty: ask in the chat.
    setup_app: str = ""


_SECTIONS = {
    "paths": {
        "openclaw",
        "tailscale",
        "gh",
        "winget",
        "state_dir",
        "incident_dir",
        "gh_login_script",
        "git",
        "secretary_config",
        "skill_dirs",
        "skills_home",
        "setup_app",
    },
    "gateway": {
        "gateway_url",
        "slow_s",
        "timeout_s",
        "cli_timeout_s",
        "startup_grace_s",
        "boot_grace_s",
        "gateway_launcher",
        "gateway_restart_file",
        "max_restarts_per_hour",
        "degraded_before_restart",
        "allow_doctor_fix",
    },
    "checks": {
        "check_tailscale",
        "check_tailscale_serve",
        "check_gh",
        "check_model_auth",
    },
    "disk": {"disk_paths", "disk_warn_gb", "disk_fail_gb", "cleanup_dirs", "cleanup_min_age_days"},
    "notify": {"notify_openclaw", "notify_toast", "notify_session_key", "renotify_hours"},
    "incidents": {"incident_git_commit", "incident_git_push"},
    "schedule": {"interval_s", "model_auth_every_min"},
}


def load_config(path: str | Path | None) -> DoctorConfig:
    """Load settings; unknown keys are an error so typos do not pass silently."""
    cfg = DoctorConfig()
    if path is None:
        return cfg
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    for section, values in data.items():
        allowed = _SECTIONS.get(section)
        if allowed is None:
            raise ValueError(f"unknown section [{section}]")
        for key, value in values.items():
            if key not in allowed:
                raise ValueError(f"unknown key {section}.{key}")
            setattr(cfg, key, value)
    every = cfg.model_auth_every_min
    if isinstance(every, bool) or not isinstance(every, int | float) or not 0 <= every <= 1440:
        raise ValueError("model_auth_every_min must be 0 to 1440 minutes")
    return cfg
