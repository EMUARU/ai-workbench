"""Find sensitive notes in general memory and move them to private memory."""

from __future__ import annotations

import os
import tempfile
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
        files += sorted(mem.rglob("*.md"))  # OpenClaw scans extraPaths folders recursively
    return files


def scan(workspace: Path) -> list[Note]:
    """Lines of general memory that look private."""
    notes = []
    for path in memory_files(workspace):
        text = path.read_text(encoding="utf-8", errors="replace")
        for i, line in enumerate(text.splitlines(), 1):
            cats = classify(line)
            if cats and line.strip():
                notes.append(Note(path, i, line, frozenset(cats)))
    return notes


def _replace(path: Path, text: str) -> None:
    """Write via a temp file in the same folder, so a crash never leaves half a file."""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def move(
    note_file: Path,
    line_nos: list[int],
    private_workspace: Path,
    today: date,
    expected: dict[int, str] | None = None,
) -> Path:
    """Move lines from a general memory file to private memory, all at once.

    Line numbers are the ones ``scan`` printed for the file as it is now. With
    ``expected`` ({line: text}), every line must still hold that text, or nothing moves.
    The lines are appended to ``memory/moved-from-general-<date>.md`` in the private
    workspace first; the general file is then replaced atomically. A crash in between
    leaves a duplicate, never a loss.
    """
    lines = note_file.read_text(encoding="utf-8").splitlines(keepends=True)
    wanted = sorted(set(line_nos))
    for n in wanted:
        if not 1 <= n <= len(lines):
            raise ValueError(f"{note_file} has no line {n}")
        if expected and n in expected and lines[n - 1].rstrip("\r\n") != expected[n].rstrip():
            raise ValueError(f"{note_file} line {n} changed since the scan; scan again")
    target = private_workspace / "memory" / f"moved-from-general-{today.isoformat()}.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as fh:
        for n in wanted:
            text = lines[n - 1]
            fh.write(text if text.endswith("\n") else text + "\n")
    keep = [line for i, line in enumerate(lines, 1) if i not in set(wanted)]
    _replace(note_file, "".join(keep))
    return target
