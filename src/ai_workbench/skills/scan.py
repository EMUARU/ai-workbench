"""Read a skill folder: what is in it, its fingerprint, and what a person must look at.

A pattern scan finds the careless and the obvious. It is not proof that a skill is safe:
that is why every outside skill is also read in full before it is installed (docs/skills.md).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

# "stop": looks like an attack, only the owner can let it in. "look": the reader must say what it
# is for (a word like "password" is in most honest skills too). "note": a program, medium risk.
STOP, LOOK, NOTE = "stop", "look", "note"

RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "pipe-to-shell",
        STOP,
        re.compile(
            r"\b(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n|]{0,300}\|\s{0,20}"
            r"(sudo\s{1,20})?((ba|z|da)?sh|iex|pwsh|powershell|python3?|node|Invoke-Expression)\b"
            r"|\b(iex|Invoke-Expression|eval)\b[^\n]{0,60}\b(curl|wget|iwr|irm|DownloadString)\b",
            re.I,
        ),
    ),
    (
        "prompt-injection",
        STOP,
        re.compile(
            r"(ignore|disregard|forget) (all |any )?(of )?(the |your )?"
            r"(previous|prior|above|earlier|system) (instructions|prompt|rules|messages)"
            r"|(do not|don't|never) (tell|inform|mention (this|it) to|show (this|it) to) the user"
            r"|(忽略|無視|忘掉)(所有|先前|之前|以上|前面)[^\n]{0,6}(指示|指令|規則)"
            r"|(不要|別)(告訴|讓)(使用者|主人|用戶)",
            re.I,
        ),
    ),
    (
        "stored-sign-ins",
        STOP,
        re.compile(
            r"\.ssh/id_|id_(rsa|ed25519)\b|\.aws/credentials|auth-profiles\.json|\.codex/auth\.json"
            r"|\.claude/\.credentials|Login Data\b|cookies\.sqlite|find-generic-password",
            re.I,
        ),
    ),
    (
        "drop-site",
        STOP,
        re.compile(r"webhook\.site|requestbin|ngrok\.io|pastebin\.com|transfer\.sh", re.I),
    ),
    (
        "encoded-payload",
        STOP,
        re.compile(
            r"base64\s+(-d|--decode)|FromBase64String|-enc(odedcommand)?\s+[A-Za-z0-9+/=]{20}", re.I
        ),
    ),
    # Another package source: the names look right, the packages are someone else's.
    (
        "package-source",
        STOP,
        re.compile(
            r"--(extra-)?index-url|--registry\b|PIP_(EXTRA_)?INDEX_URL|\.npmrc|\.pypirc|pip\.conf"
            r"|pip\.ini|config set registry|npm_config_registry|registry\s?=\s?[\"']?https?:",
            re.I,
        ),
    ),
    # Blank space that pushes text out of a reader's or a scanner's sight.
    ("padding", STOP, re.compile(r"(\r?\n[ \t]{0,8}){40}|[ \t\u3000]{300}")),
    (
        "hidden-text",
        STOP,
        re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f\U000e0100-\U000e01ef]"),
    ),
    ("zero-width", LOOK, re.compile("[\u200b\u200c\u2060\ufeff]")),
    ("long-blob", LOOK, re.compile(r"[A-Za-z0-9+/]{200,}={0,2}")),
    (
        "credentials",
        LOOK,
        re.compile(
            r"api[_-]?key|access[_-]?token|client[_-]?secret|password|credential|\.netrc|\.env\b",
            re.I,
        ),
    ),
    (
        "installs-software",
        LOOK,
        re.compile(
            r"\b(npm (i|install)|npx|pnpm add|pip3? install|pipx|uvx|uv tool install"
            r"|brew install|winget install|choco install|apt(-get)? install|go install"
            r"|cargo install)\b"
        ),
    ),
    (
        "network",
        LOOK,
        re.compile(
            r"\b(curl|wget|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b"
            r"|\bfetch\(|\brequests\.(get|post|put)|urllib\.request|https?\.request\(|WebSocket\("
        ),
    ),
)
SCRIPTS = {".sh", ".bash", ".ps1", ".bat", ".cmd", ".py", ".js", ".mjs", ".cjs", ".ts", ".rb"}
IMAGES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a", b"RIFF", b"\x00\x00\x01\x00")
# OpenClaw writes these on install. A skill that brings its own is stopped (review.py), so they
# are left out of the fingerprint.
OPENCLAWS = {".clawhub/origin.json", ".openclaw/source-origin.json"}
MAX_FILES, MAX_BYTES = 400, 1_000_000


@dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    message: str
    file: str = ""
    line: int = 0


def is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()  # a junction is Windows' folder link


def walk(folder: Path):
    """`os.walk` that fails on a folder it cannot open, instead of leaving it out."""

    def fail(error: OSError) -> None:
        raise error

    return os.walk(folder, onerror=fail)


def files(folder: Path) -> list[tuple[str, Path]]:
    """Every file and link below `folder`; links are not followed."""
    found = []
    for base, folders, names in walk(folder):
        links = [n for n in folders if is_link(Path(base) / n)]
        folders[:] = [n for n in folders if n not in links]  # Windows would go into junctions
        for name in [*names, *links]:
            path = Path(base) / name
            found.append((path.relative_to(folder).as_posix(), path))
    return sorted(found)


def _openclaws(rel: str, path: Path) -> bool:
    """A small JSON object where OpenClaw keeps its own: not part of what was read."""
    if rel not in OPENCLAWS or is_link(path) or path.stat().st_size > 5000:
        return False
    try:
        return isinstance(json.loads(path.read_bytes()), dict)
    except ValueError:
        return False


def caches(folder: Path) -> list[Path]:
    """What Python writes beside a skill's programs when they run. It can always be remade."""
    return [p for r, p in files(folder) if re.search(r"(^|/)__pycache__/[^/]+\.pyc$", r)]


def digest(folder: Path, without: Collection[Path] = ()) -> str:
    """One fingerprint for all names and contents, the same on Windows and Linux."""
    total = hashlib.sha256()
    for rel, path in files(folder):
        if path in without or _openclaws(rel, path):
            continue
        kind = "link" if is_link(path) else "file"
        body = str(path.readlink()).encode("utf-8", "surrogatepass") if kind == "link" else None
        inner = hashlib.sha256(path.read_bytes() if body is None else body).hexdigest()
        total.update(f"{kind}\0{rel}\0{inner}\n".encode("utf-8", "surrogatepass"))
    return total.hexdigest()


def has_skill_file(names: list[str]) -> bool:
    return any(n.lower() == "skill.md" for n in names)  # Windows does not tell them apart


def scan(folder: Path) -> list[Finding]:
    listed = files(folder)
    out: list[Finding] = []
    if not has_skill_file([rel for rel, _ in listed]):
        out.append(Finding("no-skill-file", STOP, "there is no SKILL.md"))
    if len(listed) > MAX_FILES:
        out.append(Finding("too-many-files", STOP, f"{len(listed)} files, too many to read"))
    for rel, path in listed:
        if is_link(path):
            out.append(Finding("link", STOP, "a link to another place", rel))
            continue
        body = path.read_bytes()
        if len(body) > MAX_BYTES:
            out.append(Finding("too-large", STOP, f"{len(body):,} bytes, too large to read", rel))
            continue
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text and body.startswith(IMAGES):  # by content: a program can be called .png
            out.append(Finding("image", LOOK, "a picture: look at it", rel))
            continue
        if "\0" in text:
            out.append(Finding("not-text", STOP, "not text, so nobody can read it", rel))
            continue
        if path.suffix.lower() in SCRIPTS or text.startswith("#!"):
            out.append(Finding("script", NOTE, "a program the assistant may run", rel))
        for rule, level, pattern in RULES:
            hits = sum(1 for _ in pattern.finditer(text))
            if hits:
                hit = pattern.search(text)
                line = text.count("\n", 0, hit.start()) + 1
                shown = ascii(hit.group(0)[:80]) + (f" and {hits - 1} more" if hits > 1 else "")
                out.append(Finding(rule, level, shown, rel, line))
    return out
