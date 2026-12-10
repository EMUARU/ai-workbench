"""Eval task definition, stored as TOML.

Example::

    id = "T001"
    repo = "example"
    commit = "abc1234"
    tier = "routine"        # routine | medium | hard
    mode = "read-only"      # read-only | implement
    prompt = "..."
    pass_criteria = ["..."]
    tools = ["shell"]
    max_retries = 1
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TIERS = ("routine", "medium", "hard")
MODES = ("read-only", "implement")


@dataclass(frozen=True)
class EvalTask:
    id: str
    repo: str
    commit: str
    tier: str
    mode: str
    prompt: str
    pass_criteria: list[str]
    tools: list[str] = field(default_factory=list)
    max_retries: int = 0

    def __post_init__(self) -> None:
        if self.tier not in TIERS:
            raise ValueError(f"{self.id}: tier must be one of {TIERS}")
        if self.mode not in MODES:
            raise ValueError(f"{self.id}: mode must be one of {MODES}")
        if not self.pass_criteria:
            raise ValueError(f"{self.id}: pass_criteria must not be empty")
        if self.max_retries < 0:
            raise ValueError(f"{self.id}: max_retries must be >= 0")


def load_task(path: Path) -> EvalTask:
    """Load and validate one task file."""
    with path.open("rb") as f:
        data = tomllib.load(f)
    return EvalTask(**data)
