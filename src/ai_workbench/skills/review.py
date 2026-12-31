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
import time
from datetime import UTC, datetime
from pathlib import Path

from ..filelock import locked
from .scan import (
    LOOK,
    MAX_BYTES,
    NOTE,
    OPENCLAWS,
    STOP,
    Finding,
    caches,
    digest,
    files,
    has_skill_file,
    is_link,
    scan,
)

MOVABLE = ("unread", "changed", "retired", "learned")  # these become drafts again
SEVERITY = {STOP: "critical", LOOK: "warn", NOTE: "info"}
RISKS = ("low", "medium", "high")
NAME = r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}"
MAX_TOTAL = 20 * MAX_BYTES
LEARNED = "workshop-skills"  # where OpenClaw puts what an agent taught itself; stays empty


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

    def latest(self) -> dict[tuple, dict]:
        """The last word on each content: read, or switched off after it was read."""
        return {(row.get("name"), row.get("sha256")): row for row in self.all()}

    def find(self, name: str, sha: str) -> dict | None:
        row = self.latest().get((name, sha))
        return row if row and not row.get("retired") else None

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
        """A whole copy to read. It appears under its name only when it is complete."""
        target = self.place(name, sha)
        if target.is_dir():
            if digest(target) == sha:
                return target
            self._step_aside(target)
        self.to_read.mkdir(parents=True, exist_ok=True)
        new = self.to_read / f".{target.name}.{os.getpid()}"
        shutil.rmtree(new, ignore_errors=True)
        shutil.copytree(source, new, symlinks=True)
        if digest(new) != sha:
            raise ReviewError("the skill changed while it was copied")
        new.rename(target)
        return target

    def _step_aside(self, target: Path) -> None:
        """Someone changed the copy that waits: keep it under another name."""
        n = 1
        while (other := target.with_name(f"{target.name}-changed-{n}")).exists():
            n += 1
        target.rename(other)

    def move_out(self, folder: Path) -> Path:
        """Take a skill nobody read out of OpenClaw's sight; nothing is thrown away."""
        _copyable(folder)
        name = folder.name if re.fullmatch(NAME, folder.name) else "skill"
        # OpenClaw passes over dot folders. On Windows this fails when a file is in use, and
        # then nothing has happened yet.
        hidden = folder.rename(folder.with_name(f".moving-{name}-{os.getpid()}"))
        try:
            target = self.set_aside(name, hidden, digest(hidden))
            for rel in OPENCLAWS:  # not part of the fingerprint, so an equal copy may lack them
                if (hidden / rel).is_file() and not (target / rel).exists():
                    (target / rel).parent.mkdir(exist_ok=True)
                    shutil.copy2(hidden / rel, target / rel)
            note = target.with_name(f"{target.name}.from.txt")
            with note.open("a", encoding="utf-8", errors="backslashreplace") as fh:
                fh.write(f"{folder}\n")
        except (OSError, ValueError):
            hidden.rename(folder)
            raise
        shutil.rmtree(hidden, ignore_errors=True)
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

    def retire(self, name: str, sha: str, why: str) -> dict:
        """This content is switched off (ADR 0030): an old copy of it is not let in again.

        The files stay where they are until the next check. ``approve`` takes it back."""
        if len(sha) < 12 or len(why.strip()) < 10:
            raise ReviewError("give 12 characters of the fingerprint, and say why")
        found = [r for (n, s), r in self.latest().items() if n == name and str(s).startswith(sha)]
        if len(found) != 1 or found[0].get("retired"):
            raise ReviewError(f"no such skill in use: {name} {sha[:12]}")
        same = [r for r in self.all() if r.get("sha256") == found[0]["sha256"]]
        if any(r.get("name") == name and r.get("risk") == "bundled" for r in same):
            raise ReviewError("it ships with OpenClaw; take it off the agent's list instead")
        now = datetime.now(UTC).isoformat(timespec="seconds")
        row = found[0] | {"retired": True, "why": why.strip(), "at": now}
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
            _copyable(source)
            if any(rel in OPENCLAWS for rel, _ in files(source)):
                return _block("it brings a file that only OpenClaw writes on install")
            sha = digest(source)
            if self.find(name, sha):
                return {"protocolVersion": 1, "decision": "allow"}
            folder = self.set_aside(name, source, sha)
            found = scan(source)
            found.sort(key=lambda f: (STOP, LOOK, NOTE).index(f.level))  # the worst first
            shown = [_shown(f) for f in found[:20]]
            more = f" {len(found) - 20} more findings: use scan." if len(found) > 20 else ""
        except ReviewError as error:
            return _block(str(error))
        except OSError:
            return _block("the skill files cannot be read")
        old = self.latest().get((name, sha))
        state = f"was switched off: {old.get('why')}." if old else "was not read yet."
        reason = (
            f"{name} {state} Read every file in {folder}, then record it: "
            f"python -m ai_workbench.skills approve {name} --sha {sha[:12]} "
            f'--risk low|medium|high --why "...". Then install the same version again.{more}'
        )
        return _block(reason) | {"findings": shown}

    def install(self, source: Path, root: Path, name: str = "") -> tuple[Path, Path | None]:
        """Put a skill that was read into `root`: (where it is, where the older one went).

        The way in where OpenClaw's own check cannot run (Windows, docs/skills.md). It asks the
        same question; what goes in is the copy that was compared with the record."""
        source, name = source.resolve(), safe_name(name or source.resolve().name)
        if not source.is_dir() or not has_skill_file([p.name for p in source.iterdir()]):
            raise ReviewError("there is no SKILL.md directly in that folder")
        root = root.resolve()
        wrong = any(root.is_relative_to(place) for place in (self.home.resolve(), source))
        if wrong or root.name.lower() != "skills" or not root.parent.is_dir():
            raise ReviewError(f"not a skills folder of OpenClaw: {root}")
        request = {"targetType": "skill", "targetName": name, "sourcePath": str(source)}
        answer = self.answer(request | {"protocolVersion": 1})
        if answer["decision"] != "allow":
            raise ReviewError(answer["reason"])
        root.mkdir(exist_ok=True)
        # OpenClaw passes over dot folders, so it never sees half a skill.
        new, target, old = root / f".new-{name}-{os.getpid()}", root / name, None
        shutil.rmtree(new, ignore_errors=True)
        try:
            shutil.copytree(source, new, symlinks=True)
            sha = digest(new)
            if not self.find(name, sha):
                raise ReviewError("the skill changed while it was copied")
            if is_link(target):
                raise ReviewError(f"{target} leads elsewhere; remove it first")
            if target.exists():
                if digest(target) == sha:
                    return target, None
                if not target.is_dir() or not has_skill_file([p.name for p in target.iterdir()]):
                    raise ReviewError(f"{target} is not a skill (a group of them?); left as it is")
                old = self.move_out(target)
            try:
                _rename(new, target)
            except OSError:
                if old:
                    shutil.copytree(old, target)
                raise ReviewError("the files are in use; nothing changed, try again") from None
        finally:
            shutil.rmtree(new, ignore_errors=True)
        return target, old

    def check(self, roots: list[Path]) -> list[tuple[str, Path]]:
        """Installed skills that nobody read, that changed after they were read, that were
        switched off, or that an agent taught itself (``learned``, whoever read the text).

        A folder that is not there holds no skills (the learned ones, for instance), but
        when none is there the list must be wrong."""
        if not any(root.is_dir() for root in roots):
            raise ReviewError("none of the skill folders exists")
        latest = self.latest()
        read = {key for key, row in latest.items() if not row.get("retired")}
        known = {name for name, _ in latest}
        out = []
        for root, state, folder in ((r, *found) for r in roots for found in installed(r)):
            if state == "skill" and _learned(root):
                state = "learned"
            elif state == "skill":
                try:
                    key = (folder.name, digest(folder))
                    if key in read or self._used(folder, read):
                        continue
                    state = "changed" if folder.name in known else "unread"
                    state = "retired" if key in latest else state
                except OSError:
                    state = "unreadable"
            out.append((state, folder))
        return out

    def _used(self, folder: Path, read: set) -> bool:
        """A read skill whose programs ran: only Python's caches are new. They are removed, so
        one that was planted there does not stay either."""
        new = caches(folder)
        if not new or (folder.name, digest(folder, new)) not in read:
            return False
        for path in new:
            path.unlink()
        return True

    def approve_bundled(self, root: Path) -> int:
        """Record what an OpenClaw release ships. Run again after every OpenClaw update."""
        version = bundled(root)
        if not version:
            raise ReviewError("not the skills folder of an OpenClaw installation")
        # One that we read ourselves, or switched off, is part of the release now.
        read = {key for key, row in self.latest().items() if row.get("risk") == "bundled"}
        new = 0
        for folder in (f for state, f in installed(root) if state == "skill"):
            sha = digest(folder)
            if (folder.name, sha) in read:
                continue
            why = f"ships with OpenClaw {version}"
            row = {"name": folder.name, "sha256": sha, "risk": "bundled", "why": why, "owner": ""}
            self.add(row | {"at": datetime.now(UTC).isoformat(timespec="seconds")})
            new += 1
        return new


def through_link(root: Path) -> bool:
    """What is behind a link may belong to another program: it is checked, but not moved."""
    return any(is_link(p) for p in (root, *root.absolute().parents))


def _learned(root: Path) -> bool:
    """Windows and macOS open the same folder for Workshop-Skills."""
    if root.name.lower() != LEARNED:
        return False
    real = root.with_name(LEARNED)
    return root.name == LEARNED or (real.exists() and real.samefile(root))


def installed(root: Path) -> list[tuple[str, Path]]:
    """What OpenClaw finds below `root`, at any depth: ``skill``, or something to look at.

    ``link`` leads elsewhere, ``loose`` is a SKILL.md in the root itself (it hides all others),
    ``unreadable`` could not be opened. Like OpenClaw, dot folders (its own history, drafts and
    half-done installs) and ``node_modules`` are passed over."""
    out: list[tuple[str, Path]] = []
    if not root.is_dir():
        return out

    def note(error: OSError) -> None:
        out.append(("unreadable", Path(error.filename or root)))

    for base, folders, names in os.walk(root, onerror=note):
        here = Path(base)
        if has_skill_file(names):
            out.append(("loose" if here == root else "skill", here))
            if here != root:
                folders.clear()  # what is inside belongs to this skill
                continue
        folders[:] = [n for n in folders if not n.startswith(".") and n != "node_modules"]
        out += [("link", here / n) for n in folders if is_link(here / n)]
        # On Windows os.walk goes into junctions, and what is there may be another program's.
        folders[:] = [n for n in folders if not is_link(here / n)]
    return sorted(out, key=lambda row: row[1])


def _rename(new: Path, target: Path) -> None:
    """On Windows a virus scanner may hold new files open for a moment."""
    for wait in (0.2, 0.5, 1, 2):
        try:
            new.rename(target)
            return
        except PermissionError:
            time.sleep(wait)
    new.rename(target)


def _copyable(folder: Path) -> None:
    listed = files(folder)
    if any(is_link(path) for _, path in listed):
        raise ReviewError("it holds links to other places")
    if sum(path.stat().st_size for _, path in listed) > MAX_TOTAL:
        raise ReviewError("it is too large to read")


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
