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
    date = 2025-12-15           # when it was published or last changed; leave out if not shown
    says = "..."

Chat, a fixed dialogue that corrects the model once and goes on for at least five
more turns (ADR 0021, C4; shortened here)::

    id = "C401"
    kind = "chat"
    pass_criteria = ["..."]

    [[turns]]
    user = "..."

    [[turns]]
    user = "..."
    correction = "what must change from the next reply on"

The answering model gets ``EvalTask.for_answerer()``, never the file: the file holds the key.

    python -m ai_workbench.evals <folder>     # check every task file in a folder
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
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
# A public host name with a dot, an optional port, then a path, query or fragment.
_LABEL = r"[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?"
HTTPS_URL = re.compile(rf"https://{_LABEL}(\.{_LABEL})+(:(?P<port>[0-9]{{1,5}}))?([/?#]\S*)?")
ALL_KIND_FIELDS = tuple(dict.fromkeys(n for names in KIND_FIELDS.values() for n in names))
TEXT_FIELDS = ("prompt", "repo", "commit", "tier", "mode", "obvious_answer")


def _need_text(name: str, value: object) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")


def _need_date(name: str, value: object) -> None:
    if not isinstance(value, dt.date) or isinstance(value, dt.datetime):
        raise ValueError(f"{name} must be a TOML date such as 2026-12-22")


def _need_text_list(name: str, value: object) -> None:
    if not isinstance(value, list):
        raise ValueError(f"{name} must be a list of strings")
    for item in value:
        _need_text(f"each item of {name}", item)


@dataclass(frozen=True)
class Evidence:
    """A source that overturns the obvious answer."""

    url: str = field(default="", repr=False)
    date: dt.date | None = field(default=None, repr=False)  # None: the page shows no date
    says: str = field(default="", repr=False)

    def __post_init__(self) -> None:
        _need_text("url", self.url)
        match = HTTPS_URL.fullmatch(self.url)
        if not match or int(match["port"] or 443) not in range(1, 65536):
            raise ValueError("url must be a full https:// address")
        if self.date is not None:
            _need_date("date", self.date)
        _need_text("says", self.says)


@dataclass(frozen=True)
class Turn:
    """One message from the user; ``correction`` marks the one that corrects the model."""

    user: str = ""
    correction: str | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        _need_text("user", self.user)
        if self.correction is not None:
            _need_text("correction", self.correction)


@dataclass(frozen=True)
class EvalTask:
    """One task. The fields that hold the key stay out of ``repr`` so logs do not leak them."""

    id: str = ""
    repo: str = ""
    commit: str = ""
    tier: str = ""
    mode: str = ""
    prompt: str = ""
    pass_criteria: list[str] = field(default_factory=list, repr=False)
    tools: list[str] = field(default_factory=list)
    max_retries: int = 0
    kind: str = "engineering"
    obvious_answer: str = field(default="", repr=False)
    checked_on: dt.date | None = field(default=None, repr=False)
    evidence: list[Evidence] = field(default_factory=list, repr=False)
    turns: list[Turn] = field(default_factory=list, repr=False)

    def __post_init__(self) -> None:
        _need_text("id", self.id)
        if self.kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        needed = KIND_FIELDS[self.kind]
        for name in ALL_KIND_FIELDS:
            if name not in needed and getattr(self, name):
                raise ValueError(f"{name} does not apply to kind {self.kind}")
            if name in needed and name in TEXT_FIELDS:
                _need_text(name, getattr(self, name))
        _need_text_list("pass_criteria", self.pass_criteria)
        if not self.pass_criteria:
            raise ValueError("pass_criteria must not be empty")
        _need_text_list("tools", self.tools)
        if type(self.max_retries) is not int or self.max_retries < 0:
            raise ValueError("max_retries must be a whole number >= 0")
        if self.kind == "engineering":
            self._check_engineering()
        elif self.kind == "research":
            self._check_research()
        else:
            self._check_chat()

    def _check_engineering(self) -> None:
        if self.tier not in TIERS:
            raise ValueError(f"tier must be one of {TIERS}")
        if self.mode not in MODES:
            raise ValueError(f"mode must be one of {MODES}")

    def _check_research(self) -> None:
        _need_date("checked_on", self.checked_on)
        # One day of slack: the owner's calendar runs ahead of UTC.
        if self.checked_on > dt.datetime.now(dt.UTC).date() + dt.timedelta(days=1):
            raise ValueError("checked_on is in the future")
        if not self.evidence:
            raise ValueError("evidence must not be empty")
        if any(e.date and e.date > self.checked_on for e in self.evidence):
            raise ValueError("evidence date is after checked_on")

    def _check_chat(self) -> None:
        marked = [i for i, turn in enumerate(self.turns) if turn.correction]
        if len(marked) != 1:
            raise ValueError("exactly one turn must carry a correction")
        if marked[0] == 0:
            raise ValueError("the first turn has nothing to correct yet")
        if len(self.turns) - marked[0] - 1 < TURNS_AFTER_CORRECTION:
            raise ValueError(f"needs at least {TURNS_AFTER_CORRECTION} turns after the correction")

    def for_answerer(self) -> dict:
        """What the model being measured may see: no criteria, evidence or correction marks.

        For chat, send ``turns`` one at a time and wait for each reply: a model that gets
        them all at once reads the correction before it has said anything.
        """
        out: dict = {"id": self.id, "kind": self.kind, "tools": list(self.tools)}
        if self.kind == "chat":
            return out | {"turns": [turn.user for turn in self.turns]}
        out["prompt"] = self.prompt
        if self.kind == "engineering":
            out |= {"repo": self.repo, "commit": self.commit, "mode": self.mode}
        return out


def _build(cls: type, data: object, where: str):
    """Build a dataclass from TOML data; every mistake is a ValueError naming the field."""
    if not isinstance(data, dict):
        raise ValueError(f"{where}: must be a table")
    unknown = set(data) - {f.name for f in fields(cls)}
    if unknown:
        raise ValueError(f"{where}: unknown key {', '.join(map(repr, sorted(unknown)))}")
    try:
        return cls(**data)
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc


def load_task(path: Path) -> EvalTask:
    """Load and validate one task file."""
    with path.open("rb") as f:
        data = tomllib.load(f)
    kind = data.get("kind", "engineering")
    if kind in KINDS:
        extra = [n for n in ALL_KIND_FIELDS if n in data and n not in KIND_FIELDS[kind]]
        if extra:  # even when empty: the field is there by mistake
            raise ValueError(f"{path.name}: {', '.join(extra)} does not apply to kind {kind}")
    for key, cls in (("evidence", Evidence), ("turns", Turn)):
        if key not in data:
            continue
        if not isinstance(data[key], list):
            raise ValueError(f"{path.name}: {key} must be written as [[{key}]]")
        data[key] = [
            _build(cls, item, f"{path.name}: {key} {n}") for n, item in enumerate(data[key], 1)
        ]
    return _build(EvalTask, data, path.name)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m ai_workbench.evals")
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
