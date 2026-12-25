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
from .scan import LOOK, MAX_BYTES, NOTE, STOP, Finding, digest, files, is_link, scan

SEVERITY = {STOP: "critical", LOOK: "warn", NOTE: "info"}
RISKS = ("low", "medium", "high")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
MAX_TOTAL = 50 * MAX_BYTES


class ReviewError(ValueError):
    """Something the caller must put right; the text is safe to show."""


def safe_name(name: str) -> str:
    """A name is used as a folder name, so it may only hold what a skill name holds."""
    if not re.fullmatch(NAME, name):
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

    def place(self, name: str, sha: str) -> Path:
        """Where this content waits to be read. Other content of the same name stays there."""
        return self.to_read / f"{name}-{sha[:12]}"

    def set_aside(self, name: str, source: Path, sha: str) -> Path:
        if sum(p.lstat().st_size for _, p in files(source)) > MAX_TOTAL:
            raise ReviewError("the skill is too large to read")
        target = self.place(name, sha)
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(source, target, symlinks=True)
        return target

    def move_out(self, folder: Path) -> Path:
        """Take a skill nobody read out of OpenClaw's sight; nothing is thrown away."""
        name = folder.name if re.fullmatch(NAME, folder.name) else "skill"
        target = self.place(name, digest(folder))
        self.to_read.mkdir(parents=True, exist_ok=True)
        if target.exists():  # the same content was moved out before
            shutil.rmtree(folder)
        else:
            shutil.move(folder, target)
        return target

    def approve(
        self, name: str, *, folder: Path | None, risk: str, why: str, owner: str, sha: str
    ) -> dict:
        """Write down that `name` was read in full. `sha` is what the reader was shown."""
        folder = folder or self.place(safe_name(name), sha)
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
            found.sort(key=lambda f: (STOP, LOOK, NOTE).index(f.level))  # the worst first
            shown = [_shown(f) for f in found[:20]]
            more = f" {len(found) - 20} more findings: use scan." if len(found) > 20 else ""
            if self.find(name, sha):
                return {"protocolVersion": 1, "decision": "allow", "findings": shown}
            folder = self.set_aside(name, source, sha)
        except ReviewError as error:
            return _block(str(error))
        except OSError:
            return _block("the skill files cannot be read")
        reason = (
            f"{name} was not read yet. Read every file in {folder}, then record it: "
            f"python -m ai_workbench.skills approve {name} --sha {sha[:12]} "
            f'--risk low|medium|high --why "...". Then install the same version again.{more}'
        )
        return _block(reason) | {"findings": shown}

    def check(self, roots: list[Path]) -> list[tuple[str, Path]]:
        """Installed skills that nobody read, or that changed after they were read.

        A folder that is not there holds no skills (the learned ones, for instance), but
        when none is there the list must be wrong."""
        if not any(root.is_dir() for root in roots):
            raise ReviewError("none of the skill folders exists")
        rows = self.all()
        read = {(r.get("name"), r.get("sha256")) for r in rows}
        known = {name for name, _ in read}
        out = []
        for folder in (f for root in roots for f in installed(root)):
            if is_link(folder):
                out.append(("link", folder))
            elif (folder.name, digest(folder)) not in read:
                out.append(("changed" if folder.name in known else "unread", folder))
        return out

    def approve_bundled(self, root: Path) -> int:
        """Record what an OpenClaw release ships. Run again after every OpenClaw update."""
        version = bundled(root)
        if not version:
            raise ReviewError("not the skills folder of an OpenClaw installation")
        rows = self.all()
        read = {(r.get("name"), r.get("sha256")) for r in rows}
        new = 0
        for folder in installed(root):
            sha = digest(folder)
            if (folder.name, sha) in read:
                continue
            why = f"ships with OpenClaw {version}"
            row = {"name": folder.name, "sha256": sha, "risk": "bundled", "why": why, "owner": ""}
            self.add(row | {"at": datetime.now(UTC).isoformat(timespec="seconds")})
            new += 1
        return new


def installed(root: Path) -> list[Path]:
    """The skill folders OpenClaw finds below `root`, at any depth, and links to elsewhere."""
    out = []
    for base, folders, names in os.walk(root):
        here = Path(base)
        if "SKILL.md" in names and here != root:
            out.append(here)
            folders.clear()  # what is inside belongs to this skill
            continue
        out += [here / n for n in folders if is_link(here / n)]
    return sorted(out)


def bundled(root: Path) -> str:
    """The OpenClaw version whose own skills folder `root` is, or nothing."""
    try:
        package = json.loads((root.resolve().parent / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    ours = isinstance(package, dict) and package.get("name") == "openclaw"
    return str(package.get("version") or "") if ours and root.name == "skills" else ""


def _block(reason: str) -> dict:
    return {"protocolVersion": 1, "decision": "block", "reason": reason[:1000]}


def _shown(f: Finding) -> dict:
    row = {"ruleId": f.rule, "severity": SEVERITY[f.level], "message": f.message}
    if f.file:
        row["file"] = f.file
    if f.line:
        row["line"] = f.line
    return row
