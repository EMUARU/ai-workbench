"""The record of read skills, and the answer OpenClaw gets before it installs one.

A skill may be installed only when this exact content was read and written down here. The
first try is stopped and the files are set aside in ``to-read/``; after the reading is
recorded the same install goes through. A new version is new content, so it is read again.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

from ..filelock import locked
from .scan import LOOK, MAX_BYTES, NOTE, STOP, Finding, digest, files, scan

SEVERITY = {STOP: "critical", LOOK: "warn", NOTE: "info"}
RISKS = ("low", "medium", "high")
MAX_TOTAL = 50 * MAX_BYTES


class ReviewError(ValueError):
    """Something the caller must put right; the text is safe to show."""


def safe_name(name: str) -> str:
    """A name is used as a folder name, so it may only hold what a skill name holds."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}", name) or name.endswith("."):
        raise ReviewError("not a valid skill name")
    return name


class Reviews:
    def __init__(self, home: Path) -> None:
        self.home = home
        self.file = home / "reviews.json"
        self.to_read = home / "to-read"

    def all(self) -> list[dict]:
        if not self.file.exists():
            return []
        try:
            rows = json.loads(self.file.read_text(encoding="utf-8"))
        except ValueError as error:
            raise ReviewError("reviews.json cannot be read") from error
        if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
            raise ReviewError("reviews.json is not a list of reviews")
        return rows

    def find(self, name: str, sha: str) -> dict | None:
        for row in reversed(self.all()):
            if row.get("name") == name and row.get("sha256") == sha:
                return row
        return None

    def add(self, row: dict) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        with locked(self.file):
            rows = [*self.all(), row]
            new = self.file.with_suffix(f".{os.getpid()}.new")
            new.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            new.replace(self.file)

    def set_aside(self, name: str, source: Path) -> Path:
        if sum(p.lstat().st_size for _, p in files(source)) > MAX_TOTAL:
            raise ReviewError("the skill is too large to read")
        target = self.to_read / name
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(source, target, symlinks=True)
        return target

    def approve(
        self, name: str, *, folder: Path | None, risk: str, why: str, owner: str, sha: str
    ) -> dict:
        """Write down that `name` was read in full. `sha` is what the reader was shown."""
        folder = folder or self.to_read / safe_name(name)
        if not folder.is_dir():
            raise ReviewError(f"nothing to read for {name}")
        found = scan(folder)
        now = digest(folder)
        if not now.startswith(sha) or len(sha) < 12:
            raise ReviewError(f"the content is {now[:12]}, not what was read")
        if len(why.strip()) < 10:
            raise ReviewError("say what the skill does and what the findings are for")
        if risk == "low" and any(f.level == NOTE for f in found):
            raise ReviewError("it holds programs, so the risk is at least medium")
        if not owner.strip() and (risk == "high" or any(f.level == STOP for f in found)):
            raise ReviewError("high risk: the owner must agree first; pass their words")
        row = {
            "name": name,
            "sha256": now,
            "risk": risk,
            "why": why.strip(),
            "owner": owner.strip(),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "findings": sorted({f.rule for f in found}),
        }
        self.add(row)
        return row

    def answer(self, request: dict) -> dict:
        """The answer to one OpenClaw install request (`security.installPolicy`)."""
        if request.get("protocolVersion") != 1:
            return _block("the install request has an unknown version")
        if request.get("targetType") != "skill":
            return _block("this check only knows skills; set targets to [skill]")
        try:
            name = safe_name(str(request.get("targetName") or ""))
            source = Path(str(request.get("sourcePath") or ""))
            if not source.is_absolute() or not source.is_dir():
                return _block("the skill files cannot be found")
            sha, found = digest(source), scan(source)
            shown = [_shown(f) for f in found[:20]]
            if self.find(name, sha):
                return {"protocolVersion": 1, "decision": "allow", "findings": shown}
            folder = self.set_aside(name, source)
        except ReviewError as error:
            return _block(str(error))
        except OSError:
            return _block("the skill files cannot be read")
        reason = (
            f"{name} was not read yet. Read every file in {folder}, then record it: "
            f"python -m ai_workbench.skills approve {name} --sha {sha[:12]} "
            '--risk low|medium|high --why "...". Then install the same version again.'
        )
        return _block(reason) | {"findings": shown}

    def check(self, roots: list[Path]) -> list[tuple[str, Path, list[Finding]]]:
        """Installed skills that nobody read, or that changed after they were read."""
        if missing := [str(r) for r in roots if not r.is_dir()]:
            raise ReviewError(f"no such folder: {', '.join(missing)}")
        known = {r.get("name") for r in self.all()}
        out = []
        for root in roots:
            for file in sorted(root.glob("*/SKILL.md")) + sorted(root.glob("*/*/SKILL.md")):
                folder = file.parent
                if folder.name.startswith("_") or self.find(folder.name, digest(folder)):
                    continue
                state = "changed" if folder.name in known else "unread"
                out.append((state, folder, scan(folder)))
        return out


def _block(reason: str) -> dict:
    return {"protocolVersion": 1, "decision": "block", "reason": reason[:1000]}


def _shown(f: Finding) -> dict:
    row = {"ruleId": f.rule, "severity": SEVERITY[f.level], "message": f.message}
    if f.file:
        row["file"] = f.file
    if f.line:
        row["line"] = f.line
    return row
