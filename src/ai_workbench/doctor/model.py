"""Data types shared by the self-healing doctor."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any


class Status(StrEnum):
    OK = "ok"
    STARTING = "starting"  # the service is booting inside its grace period: not a fault
    DEGRADED = "degraded"  # works, but slow or close to a limit
    FAIL = "fail"


@dataclass(frozen=True)
class CheckResult:
    """Outcome of one health check.

    ``symptom`` is a short machine key (for example ``gateway_down``) that the
    playbook uses to pick repairs; ``detail`` is a plain-language sentence.
    """

    check: str
    status: Status
    symptom: str = ""
    detail: str = ""
    elapsed_s: float | None = None

    @property
    def healthy(self) -> bool:
        return self.status in (Status.OK, Status.STARTING)


@dataclass
class StepRecord:
    action: str
    tier: int
    ok: bool
    note: str = ""


@dataclass
class Incident:
    """One fault from detection to its outcome. Written as one JSON line."""

    id: str
    started_at: str
    check: str
    symptom: str
    detail: str
    steps: list[StepRecord] = field(default_factory=list)
    outcome: str = ""  # recovered | escalated | suppressed | resolved
    ended_at: str = ""
    owner_step: str = ""  # the one thing the owner must do, when escalated
    host: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
