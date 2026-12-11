"""Incident log: one JSON line per incident, one file per month, in the private data repo."""

from __future__ import annotations

import json
from pathlib import Path

from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.model import Incident
from ai_workbench.doctor.system import System


def write_incident(cfg: DoctorConfig, incident: Incident) -> Path:
    folder = Path(cfg.incident_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{incident.started_at[:7]}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(incident.to_dict(), ensure_ascii=False) + "\n")
    return path


def sync_incidents(sys: System, cfg: DoctorConfig, count: int) -> str:
    """Commit (and, only if allowed in config, push) new incident lines.

    Pushing is off by default: it is an outward action and follows the owner's
    approval rules. The repo root is the parent of ``incident_dir``.
    """
    if not cfg.incident_git_commit or count == 0:
        return "skipped"
    repo = str(Path(cfg.incident_dir).resolve().parent)
    folder = Path(cfg.incident_dir).name
    sys.run([cfg.git, "-C", repo, "add", folder], 60)
    msg = f"chore(incidents): record {count} incident(s)"
    commit = sys.run([cfg.git, "-C", repo, "commit", "-m", msg, "--", folder], 60)
    if commit.rc != 0:
        return "commit-failed"
    if not cfg.incident_git_push:
        return "committed"
    push = sys.run([cfg.git, "-C", repo, "push"], 120)
    return "pushed" if push.rc == 0 else "push-failed"
