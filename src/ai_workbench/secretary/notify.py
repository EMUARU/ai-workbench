"""Hand a check-in to the OpenClaw agent without running inside the Gateway.

The first version gated check-ins with an OpenClaw condition trigger script.
On the laptop (OpenClaw 2026.12.8) each evaluation stalled the Gateway main
thread for ~3 minutes while it assembled the trigger's tool environment, so the
check now runs as its own background process and only talks to OpenClaw when
there is something new: one ``openclaw system event --mode now`` call, which
starts a turn in the main session (and the phone push that comes with it).
"""

from __future__ import annotations

from ai_workbench.doctor.notify import one_line
from ai_workbench.doctor.system import System
from ai_workbench.secretary.config import SecretaryConfig


def event_command(cfg: SecretaryConfig, message: str) -> list[str]:
    # openclaw.cmd cuts arguments at line breaks and cmd.exe eats some symbols:
    # one line, flags before --text, and % kept as the full-width sign.
    text = one_line(message.replace("%", "％"), limit=1500)
    cmd = [cfg.openclaw, "system", "event", "--mode", "now"]
    if cfg.session_key:
        cmd += ["--session-key", cfg.session_key]
    return [*cmd, "--text", text]


def hand_to_agent(system: System, cfg: SecretaryConfig, message: str) -> bool:
    return system.run(event_command(cfg, message), 120).rc == 0
