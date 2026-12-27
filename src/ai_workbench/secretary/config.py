"""Secretary settings, read from TOML (template: config/templates/secretary.example.toml)."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PureWindowsPath

from ai_workbench import vendors


@dataclass
class SecretaryConfig:
    # [paths]
    gh: str = "gh"
    openclaw: str = "openclaw"
    self_command: str = "secretary"  # how the agent calls this CLI (shim path)
    state_dir: str = "secretary-state"
    commitments_file: str = "secretary/commitments.jsonl"
    decisions_file: str = "secretary/decisions.jsonl"
    work_file: str = "secretary/work.sqlite3"  # delegated tasks and their evidence
    incident_dir: str = ""
    doctor_state_dir: str = ""
    quota_ledger: str = ""
    spend_ledger: str = ""  # empty: spend.csv next to quota_ledger
    # Both set: rewrite the per-turn route hints after every usage refresh (#88)
    router_config: str = ""
    route_hints: str = ""
    openclaw_config: str = ""  # openclaw.json; the panel's chat reads port and token there
    # Daily copy of the work record; empty: off
    backup_dir: str = ""
    data_repo: str = ""  # only used by backup_push
    memory_key: str = ""  # opens the memory backup; must lie outside data_repo and backup_dir
    node: str = "node"  # OpenClaw's Node, used to seal the memory backup

    # [time]
    timezone: str = "Asia/Taipei"
    quiet_start: str = "23:00"
    quiet_end: str = "08:00"

    # [github]
    github_enabled: bool = True
    github_login: str = ""
    github_repos: list[str] = field(default_factory=list)

    # [quota]
    quota_warn_pct: float = 80.0
    quota_stop: dict[str, float] = field(default_factory=dict)  # provider -> stop pct
    budget_normal_usd: float = 60.0
    budget_max_usd: float = 100.0
    budget_notice_usd: float = 0.0  # remind once a month above this (0 = off)
    # fixed fees assumed until the real charge is recorded, e.g. {"ChatGPT Plus" = 20}
    monthly_fixed: dict[str, float] = field(default_factory=dict)
    usage_refresh_min: float = 30.0  # watch: read usage this often (0 = never); see docs/usage.md
    # Providers OpenClaw must report; a missing one is named after each refresh.
    # Drop "claude" if you chose to record Claude by hand (docs/usage.md, option C).
    usage_live_providers: list[str] = field(default_factory=lambda: ["chatgpt", "claude"])
    # watch: log which OpenClaw sessions used tokens since the last check-in, so the
    # usage report can tell the owner's own use from the platform's
    platform_activity_poll: bool = True

    # [commitments]
    due_soon_hours: float = 24.0
    due_now_hours: float = 2.0

    # [mail]
    mail_enabled: bool = False
    mail_command: list[str] = field(default_factory=list)
    vip_senders: list[str] = field(default_factory=list)
    urgent_keywords: list[str] = field(default_factory=list)
    mute_senders: list[str] = field(default_factory=list)

    # [calendar]
    calendar_enabled: bool = False
    calendar_command: list[str] = field(default_factory=list)
    remind_before_min: float = 60.0

    # [checkin]
    interval_min: float = 30.0
    # False: no morning, evening and weekly reports. Things are on the phone panel's list,
    # and after each of ``brief_times`` the phone rings at most once, if something is new.
    reports: bool = True
    session_key: str = ""  # empty: the agent's main session
    max_items_per_push: int = 5
    ack_timeout_min: float = 90.0
    # The phone push waits this long for the agent's reply, then goes out without it (#58).
    reply_wait_min: float = 10.0
    # Interruption cap (ADR 0020, proof theorem 3): unasked check-ins per local day.
    # Batches with a critical item spend max_critical_per_day first. 0 and 0 = no cap.
    max_interrupts_per_day: int = 3
    max_critical_per_day: int = 2

    # [push]  phone push through ntfy (OpenClaw only pushes to paired devices)
    ntfy_enabled: bool = False
    ntfy_server: str = "https://ntfy.sh"
    ntfy_topic: str = ""  # long random name; keep it in the private config
    ntfy_token: str = ""  # only for a protected/self-hosted server
    ntfy_click: str = ""  # URL opened when the push is tapped (OpenClaw web UI)
    ntfy_message: str = "點開看 OpenClaw"

    # [rules]
    auto: list[str] = field(default_factory=list)
    ask: list[str] = field(default_factory=list)
    never: list[str] = field(default_factory=list)

    # [prep]  prepared work (ADR 0020): drafts before deadlines, decisions in briefs
    prep_enabled: bool = False
    prep_hours: float = 4.0  # upper bound on how long one preparation takes
    brief_times: list[str] = field(default_factory=lambda: ["08:30", "21:00"])  # jobs.py
    prep_routines: list[dict] = field(default_factory=list)
    # The OpenClaw agent that prepares. It must be limited to web tools (prep_agent.py).
    # Empty: the main agent hands the job to a sub-agent, held back only by its rules.
    prep_agent: str = ""

    # [backup]
    backup_keep_days: int = 14
    backup_push: bool = False  # an outward action: only with the owner's yes
    # scope -> facts file, sealed every day (ADR 0031); empty: off
    memory_files: dict[str, str] = field(default_factory=dict)

    # [private]  private conversations (ADR 0008)
    private_keep_days: float = 0  # deleted this long after their last use; 0: kept
    private_agent: str = "private"

    # [quota]
    claude_login_renew: bool = False  # renew the Claude Code sign-in before it expires

    # [vendors.<id>]  changes to the built-in vendor table (docs/vendors.md)
    vendors: dict[str, dict] = field(default_factory=dict)

    # [persona]  display names only (ADR 0020); empty = today's 祕書/老闆 text
    theme: str = ""  # default | manor | office
    owner_title: str = ""  # how the team addresses the owner (empty: 老闆)
    names: dict[str, str] = field(default_factory=dict)  # role id -> own name
    persona_section_ok: bool = True  # False: [persona] was not a table (falls back)

    # [panel]  the phone panel (docs/panel.md)
    panel_port: int = 8765  # on this machine only; Tailscale Serve brings it to the phone
    panel_owner_login: str = ""  # Tailscale login that may open it (empty: this machine only)
    panel_chat: bool = False  # chat inside the panel; needs [paths] openclaw_config
    panel_chat_session: str = "agent:main:main"  # the one conversation it shows
    panel_cards: bool = False  # each card has its own conversation (needs plugins/card-page)
    panel_voice: bool = False  # speak instead of typing; OpenClaw writes the words down
    # Who reads answers aloud: "" is the phone itself. "microsoft" gets the words that are read;
    # "tts-local-cli" is a program on this computer that is set in OpenClaw.
    panel_speaker: str = ""
    # Voices of the owner's own (docs/panel.md): a folder with characters.toml, read by a
    # program on this computer. When it cannot speak, panel_speaker does.
    panel_characters: str = ""
    panel_characters_port: int = 8768
    panel_characters_free_mb: int = 5500  # free on the graphics card, or it is not woken
    panel_private: str = "off"  # the private chat: "lock" (PIN, fingerprint), "confirm", "open"
    panel_private_leave_min: float = 15  # it closes by itself after this long without a touch

    folder: str = ""  # the settings file's folder, set by load_config; not a setting

    @property
    def brief_lag_min(self) -> float:
        """How long after one of ``brief_times`` the owner may hear of it. A report starts
        on time; the reminder comes with the first check after it, and a check takes time."""
        return 0.0 if self.reports else 2 * self.interval_min

    @property
    def quota_file(self) -> Path:
        """Where readings are kept. An empty ``quota_ledger`` still has a place for
        readings recorded by hand; it only keeps the briefs from watching it."""
        return Path(self.quota_ledger or Path(self.folder, "ledger", "quota-daily.csv"))


_SECTIONS = {
    "paths": {
        "gh",
        "openclaw",
        "self_command",
        "state_dir",
        "commitments_file",
        "decisions_file",
        "work_file",
        "incident_dir",
        "doctor_state_dir",
        "quota_ledger",
        "spend_ledger",
        "router_config",
        "route_hints",
        "openclaw_config",
        "backup_dir",
        "data_repo",
        "memory_key",
        "node",
    },
    "time": {"timezone", "quiet_start", "quiet_end"},
    "github": {"github_enabled", "github_login", "github_repos"},
    "quota": {
        "quota_warn_pct",
        "quota_stop",
        "budget_normal_usd",
        "budget_max_usd",
        "budget_notice_usd",
        "monthly_fixed",
        "usage_refresh_min",
        "usage_live_providers",
        "platform_activity_poll",
        "claude_login_renew",
    },
    "commitments": {"due_soon_hours", "due_now_hours"},
    "mail": {"mail_enabled", "mail_command", "vip_senders", "urgent_keywords", "mute_senders"},
    "calendar": {"calendar_enabled", "calendar_command", "remind_before_min"},
    "checkin": {
        "interval_min",
        "reports",
        "session_key",
        "max_items_per_push",
        "ack_timeout_min",
        "reply_wait_min",
        "max_interrupts_per_day",
        "max_critical_per_day",
    },
    "push": {
        "ntfy_enabled",
        "ntfy_server",
        "ntfy_topic",
        "ntfy_token",
        "ntfy_click",
        "ntfy_message",
    },
    "rules": {"auto", "ask", "never"},
    "prep": {"prep_enabled", "prep_hours", "brief_times", "prep_routines", "prep_agent"},
    "backup": {"backup_keep_days", "backup_push", "memory_files"},
    "private": {"private_keep_days", "private_agent"},
    "persona": {"theme", "owner_title", "names"},
    "panel": {
        "panel_port",
        "panel_owner_login",
        "panel_chat",
        "panel_chat_session",
        "panel_cards",
        "panel_voice",
        "panel_speaker",
        "panel_characters",
        "panel_characters_port",
        "panel_characters_free_mb",
        "panel_private",
        "panel_private_leave_min",
    },
}


# [paths] that name a file or folder; the others are commands, looked up on PATH.
_FILES = _SECTIONS["paths"] - {"gh", "openclaw", "self_command"}


def _absolute(value: str, folder: PurePath) -> str:
    """``value`` counted from ``folder``. ``/data`` takes the drive of ``folder``."""
    win = PureWindowsPath(value)
    if win.drive and not win.root:  # C:data depends on what is current on drive C
        raise ValueError(f"{value}: write a slash after the drive letter")
    return value if win.is_absolute() else str(folder / value)


def _anchor(cfg: SecretaryConfig, folder: PurePath) -> None:
    """Relative paths, the defaults too, count from the settings file's folder: the
    watcher, the agent's commands and doctor start in different folders, and must not
    each keep their own work record."""
    for key in _FILES:
        if value := getattr(cfg, key):
            try:
                setattr(cfg, key, _absolute(value, folder))
            except ValueError as exc:
                raise ValueError(f"paths.{key} = {exc}") from None
    if cfg.panel_characters and isinstance(cfg.panel_characters, str):
        try:
            cfg.panel_characters = _absolute(cfg.panel_characters, folder)
        except ValueError as exc:
            raise ValueError(f"panel.panel_characters = {exc}") from None
    cfg.folder = str(folder)


def load_config(path: str | Path | None) -> SecretaryConfig:
    """Load settings; unknown keys are an error so typos do not pass silently."""
    cfg = SecretaryConfig()
    if path is None:
        return cfg
    data = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    for section, values in data.items():
        if section == "vendors":
            if not isinstance(values, dict):
                raise ValueError("[vendors] must be a table")
            vendors.resolve(values)  # a mistake is reported here, not in the watcher
            cfg.vendors = values
            continue
        allowed = _SECTIONS.get(section)
        if allowed is None:
            raise ValueError(f"unknown section [{section}]")
        if section == "persona" and not isinstance(values, dict):
            cfg.persona_section_ok = False  # ADR 0020: an invalid persona falls back
            continue
        if not isinstance(values, dict):
            raise ValueError(f"[{section}] must be a table, not {type(values).__name__}")
        for key, value in values.items():
            if key not in allowed:
                raise ValueError(f"unknown key {section}.{key}")
            setattr(cfg, key, value)
    _anchor(cfg, Path(path).absolute().parent)
    return cfg
