"""Find sensitive notes in general memory and move them to private memory."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from ai_workbench.scopes.sensitive import classify

MEMORY_FILES = ("MEMORY.md", "USER.md")


@dataclass(frozen=True)
class Note:
    file: Path
    line_no: int  # 1-based
    text: str
    categories: frozenset[str]


def memory_files(workspace: Path) -> list[Path]:
    files = [workspace / name for name in MEMORY_FILES if (workspace / name).is_file()]
    mem = workspace / "memory"
    if mem.is_dir():
        files += sorted(mem.glob("*.md"))
    return files


def scan(workspace: Path) -> list[Note]:
    """Lines of general memory that look private."""
    notes = []
    for path in memory_files(workspace):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            cats = classify(line)
            if cats and line.strip():
                notes.append(Note(path, i, line, frozenset(cats)))
    return notes


def move(note_file: Path, line_no: int, private_workspace: Path, today: date) -> Path:
    """Move one line from a general memory file to private memory.

    The line is appended to ``memory/moved-from-general-<date>.md`` in the private
    workspace first, then removed from the general file, so a crash in between leaves
    a duplicate, never a loss.
    """
    lines = note_file.read_text(encoding="utf-8").splitlines(keepends=True)
    if not 1 <= line_no <= len(lines):
        raise ValueError(f"{note_file} has no line {line_no}")
    text = lines[line_no - 1]
    target = private_workspace / "memory" / f"moved-from-general-{today.isoformat()}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        fh.write(text if text.endswith("\n") else text + "\n")
    del lines[line_no - 1]
    note_file.write_text("".join(lines), encoding="utf-8")
    return target
