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
    # The last line tells the agent how to report back, so a long list is cut before it.
    body, _, last = message.replace("%", "％").rpartition("\n")
    last = one_line(last, limit=1500)
    text = one_line(f"{one_line(body, limit=1499 - len(last))}\n{last}", limit=1500)
    cmd = [cfg.openclaw, "system", "event", "--mode", "now"]
    if cfg.session_key:
        cmd += ["--session-key", cfg.session_key]
    return [*cmd, "--text", text]


def hand_over(system: System, cfg: SecretaryConfig, message: str) -> tuple[bool, bool]:
    """(handed over, unclear). Unclear: the call timed out, so OpenClaw may have it."""
    res = system.run(event_command(cfg, message), 120)
    return res.rc == 0, res.timed_out


def hand_to_agent(system: System, cfg: SecretaryConfig, message: str) -> bool:
    return system.run(event_command(cfg, message), 120).rc == 0
