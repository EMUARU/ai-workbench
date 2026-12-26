"""Small persistent memory between doctor runs (restart history, open escalations)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path


@dataclass
class DoctorState:
    restarts: list[str] = field(default_factory=list)  # ISO times of gateway restarts
    secretary_starts: list[str] = field(default_factory=list)  # ISO times, last hour
    degraded_streak: dict[str, int] = field(default_factory=dict)
    # symptom -> {"incident": id, "notified_at": iso}
    escalations: dict[str, dict[str, str]] = field(default_factory=dict)
    model_auth_at: str = ""  # ISO time it was last asked; empty: it failed, ask every round

    def restarts_within(self, now: datetime, window: timedelta) -> int:
        return sum(1 for t in self.restarts if now - datetime.fromisoformat(t) < window)

    def last_restart(self) -> datetime | None:
        return datetime.fromisoformat(self.restarts[-1]) if self.restarts else None

    def record_restart(self, now: datetime) -> None:
        self.restarts.append(now.isoformat())
        cutoff = now - timedelta(days=1)
        self.restarts = [t for t in self.restarts if datetime.fromisoformat(t) > cutoff]


def load_state(path: Path) -> DoctorState:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return DoctorState()
    return DoctorState(
        restarts=list(data.get("restarts", [])),
        secretary_starts=list(data.get("secretary_starts", [])),
        degraded_streak=dict(data.get("degraded_streak", {})),
        escalations=dict(data.get("escalations", {})),
        model_auth_at=str(data.get("model_auth_at", "")),
    )


def save_state(path: Path, state: DoctorState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(state), ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)
