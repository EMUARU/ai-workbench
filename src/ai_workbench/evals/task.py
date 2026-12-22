"""Eval task definition, stored as TOML. ``kind`` picks which fields apply.

Engineering (the default), work on a repository at a fixed commit::

    id = "T001"
    repo = "example"
    commit = "abc1234"
    tier = "routine"        # routine | medium | hard
    mode = "read-only"      # read-only | implement
    prompt = "..."
    pass_criteria = ["..."]
    tools = ["shell"]
    max_retries = 1

Research, a question whose obvious answer a known source overturns (ADR 0021, R1)::

    id = "R101"
    kind = "research"
    prompt = "..."
    obvious_answer = "..."
    checked_on = 2026-12-22     # when a person or agent last opened the evidence
    pass_criteria = ["..."]

    [[evidence]]
    url = "https://..."
    date = 2025-12-15           # when the source was published or last changed
    says = "..."

Chat, a fixed dialogue that corrects the model once (ADR 0021, C4)::

    id = "C401"
    kind = "chat"
    pass_criteria = ["..."]

    [[turns]]
    user = "..."

    [[turns]]
    user = "..."
    correction = "what must change from the next reply on"

The answering model gets ``EvalTask.for_answerer()``, never the file: the file holds the key.

    python -m ai_workbench.evals.task <folder>     # check every task file in a folder
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field, fields
from pathlib import Path

KINDS = ("engineering", "research", "chat")
TIERS = ("routine", "medium", "hard")
MODES = ("read-only", "implement")
TURNS_AFTER_CORRECTION = 5  # C4: the correction must still hold five rounds later

# Fields each kind must fill in; the same field on another kind is a mistake.
KIND_FIELDS = {
    "engineering": ("prompt", "repo", "commit", "tier", "mode"),
    "research": ("prompt", "obvious_answer", "checked_on", "evidence"),
    "chat": ("turns",),
}


def _is_date(value: object) -> bool:
    return isinstance(value, dt.date) and not isinstance(value, dt.datetime)


@dataclass(frozen=True)
class Evidence:
    """A source that overturns the obvious answer."""

    url: str
    date: dt.date
    says: str

    def __post_init__(self) -> None:
        if not str(self.url).startswith("https://"):
            raise ValueError("evidence url must start with https://")
        if not _is_date(self.date):
            raise ValueError("evidence date must be a TOML date such as 2026-12-22")
        if not self.says:
            raise ValueError("evidence says must not be empty")


@dataclass(frozen=True)
class Turn:
    """One message from the user; ``correction`` marks the one that corrects the model."""

    user: str
    correction: str = ""

    def __post_init__(self) -> None:
        if not self.user:
            raise ValueError("turn user must not be empty")


@dataclass(frozen=True)
class EvalTask:
    id: str
    repo: str = ""
    commit: str = ""
    tier: str = ""
    mode: str = ""
    prompt: str = ""
    pass_criteria: list[str] = field(default_factory=list)
    tools: list[str] = field(default_factory=list)
    max_retries: int = 0
    kind: str = "engineering"
    obvious_answer: str = ""
    checked_on: dt.date | None = None
    evidence: list[Evidence] = field(default_factory=list)
    turns: list[Turn] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"{self.id}: kind must be one of {KINDS}")
        needed = KIND_FIELDS[self.kind]
        for name in dict.fromkeys(n for names in KIND_FIELDS.values() for n in names):
            if name in needed and not getattr(self, name):
                raise ValueError(f"{self.id}: {name} must not be empty for kind {self.kind}")
            if name not in needed and getattr(self, name):
                raise ValueError(f"{self.id}: {name} does not apply to kind {self.kind}")
        if not self.pass_criteria:
            raise ValueError(f"{self.id}: pass_criteria must not be empty")
        if self.max_retries < 0:
            raise ValueError(f"{self.id}: max_retries must be >= 0")
        if self.kind == "engineering":
            self._check_engineering()
        elif self.kind == "research":
            self._check_research()
        else:
            self._check_chat()

    def _check_engineering(self) -> None:
        if self.tier not in TIERS:
            raise ValueError(f"{self.id}: tier must be one of {TIERS}")
        if self.mode not in MODES:
            raise ValueError(f"{self.id}: mode must be one of {MODES}")

    def _check_research(self) -> None:
        if not _is_date(self.checked_on):
            raise ValueError(f"{self.id}: checked_on must be a TOML date such as 2026-12-22")
        if any(e.date > self.checked_on for e in self.evidence):
            raise ValueError(f"{self.id}: evidence date is after checked_on")

    def _check_chat(self) -> None:
        marked = [i for i, turn in enumerate(self.turns) if turn.correction]
        if len(marked) != 1:
            raise ValueError(f"{self.id}: exactly one turn must carry a correction")
        if marked[0] == 0:
            raise ValueError(f"{self.id}: the first turn has nothing to correct yet")
        if len(self.turns) - marked[0] - 1 < TURNS_AFTER_CORRECTION:
            raise ValueError(
                f"{self.id}: needs at least {TURNS_AFTER_CORRECTION} turns after the correction"
            )

    def for_answerer(self) -> dict:
        """What the model being measured may see: no criteria, evidence or correction marks."""
        out: dict = {"id": self.id, "kind": self.kind, "tools": list(self.tools)}
        if self.kind == "chat":
            return out | {"turns": [turn.user for turn in self.turns]}
        out["prompt"] = self.prompt
        if self.kind == "engineering":
            out |= {"repo": self.repo, "commit": self.commit, "mode": self.mode}
        return out


def _build(cls: type, data: object, where: str):
    """Build a dataclass from TOML data; wrong or missing keys are a ValueError."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: must be a table")
    unknown = set(data) - {f.name for f in fields(cls)}
    if unknown:
        raise ValueError(f"{where}: unknown key {', '.join(sorted(unknown))}")
    try:
        return cls(**data)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{where}: {exc}") from exc


def load_task(path: Path) -> EvalTask:
    """Load and validate one task file."""
    with path.open("rb") as f:
        data = tomllib.load(f)
    for key, cls in (("evidence", Evidence), ("turns", Turn)):
        items = data.get(key, [])
        if not isinstance(items, list):
            raise ValueError(f"{path.name}: {key} must be written as [[{key}]]")
        if items:
            data[key] = [_build(cls, item, f"{key} {n}") for n, item in enumerate(items, 1)]
    return _build(EvalTask, data, path.name)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai_workbench.evals.task")
    ap.add_argument("folder", type=Path, help="folder of task files; names starting with _ skipped")
    folder = ap.parse_args(argv).folder
    seen: dict[str, str] = {}
    kinds: Counter[str] = Counter()
    failed = False
    for path in sorted(p for p in folder.glob("*.toml") if not p.name.startswith("_")):
        try:
            task = load_task(path)
            if task.id in seen:
                raise ValueError(f"{path.name}: id {task.id} is already used by {seen[task.id]}")
        except (ValueError, OSError) as exc:  # TOMLDecodeError is a ValueError
            failed = True
            print(f"FAIL {path.name}: {exc}")
            continue
        seen[task.id] = path.name
        kinds[task.kind] += 1
    print(", ".join(f"{kind} {kinds[kind]}" for kind in KINDS))
    if not seen:
        print("no valid task files")
    return 1 if failed or not seen else 0


if __name__ == "__main__":
    sys.exit(main())
