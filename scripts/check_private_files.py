"""Fail if personal data would be published in this public repo.

The public repo holds code, templates and docs only. Personal data lives in the
private data repo (ai-workbench-data) or on the laptop. See docs/data-boundary.md.

Two checks over the files git tracks:

1. **Paths.** OpenClaw memory and persona files (``USER.md``, ``MEMORY.md``,
   ``SOUL.md``, ``IDENTITY.md``, ``DREAMS.md``, anything under a ``memory/``
   folder), ledgers, journals, incident logs, commitment lists, OpenClaw state
   and config files.
2. **Contents.** A Tailscale machine address (``*.ts.net``) or a filled-in
   ntfy topic, which act like passwords for reaching the owner.

``.gitignore`` already blocks these paths, but ``git add -f`` and renames slip
past it; this check runs in CI on every pull request.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent

PRIVATE_NAMES = {
    # OpenClaw workspace memory and persona
    "user.md",
    "memory.md",
    "soul.md",
    "identity.md",
    "dreams.md",
    "facts-log.jsonl",
    # ledgers, logs and state
    "quota-daily.csv",
    "spend.csv",
    "handoffs.csv",
    "ratings.csv",
    "commitments.jsonl",
    "cards.json",
    "openclaw.json",
    "auth-profiles.json",
    "usage-refresh.txt",
    "state.json",
}
PRIVATE_DIRS = {"memory", "incidents", "journal", "ledger", "openclaw-workspace", ".openclaw"}
PRIVATE_SUFFIXES = {".sqlite", ".sqlite3", ".db"}
CONTENT_RULES = {
    "tailscale-address": re.compile(r"\b[a-z0-9-]+\.tail[0-9a-f]{4,}\.ts\.net\b", re.I),
    "ntfy-topic": re.compile(r"""^\s*ntfy_topic\s*=\s*["'][^"']+["']""", re.M),
}
TEXT_SUFFIXES = {".md", ".toml", ".py", ".ps1", ".yml", ".yaml", ".json", ".txt", ".cmd", ""}


def tracked_files(root: Path = ROOT) -> list[str]:
    out = subprocess.run(  # noqa: S603 - fixed argv, no shell
        ["git", "ls-files", "-z"],  # noqa: S607 - git from PATH
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def path_problem(path: str) -> str | None:
    p = PurePosixPath(path)
    if p.name.lower() in PRIVATE_NAMES:
        return f"private file name {p.name}"
    folders = {part.lower() for part in p.parts[:-1]}
    if folders & PRIVATE_DIRS:
        return f"private folder {sorted(folders & PRIVATE_DIRS)[0]}/"
    if p.suffix.lower() in PRIVATE_SUFFIXES:
        return f"database file {p.suffix}"
    return None


def content_problems(path: Path) -> list[str]:
    if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="ignore")
    return [rule for rule, rx in CONTENT_RULES.items() if rx.search(text)]


def check(root: Path = ROOT, files: list[str] | None = None) -> list[str]:
    problems = []
    for rel in files if files is not None else tracked_files(root):
        why = path_problem(rel)
        if why:
            problems.append(f"{rel}: {why}")
        problems += [f"{rel}: {rule}" for rule in content_problems(root / rel)]
    return problems


def main() -> int:
    problems = check()
    for line in problems:
        print(line)
    if problems:
        print("personal data must go to the private data repo; see docs/data-boundary.md")
        return 1
    print("no personal data found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
