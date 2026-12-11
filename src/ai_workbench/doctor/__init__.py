"""Self-healing doctor: health checks, tiered automatic repair, escalation, incident log.

Tier 1 restarts, tier 2 applies known fixes, tier 3 tells the owner the one step
left. See ``docs/self-healing.md``.
"""

from ai_workbench.doctor.engine import Doctor, RoundReport
from ai_workbench.doctor.model import CheckResult, Incident, Status

__all__ = ["CheckResult", "Doctor", "Incident", "RoundReport", "Status"]
