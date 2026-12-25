"""Read a skill folder: what is in it, its fingerprint, and what a person must look at.

A pattern scan finds the careless and the obvious. It is not proof that a skill is safe:
that is why every outside skill is also read in full before it is installed (docs/skills.md).
"""

from __future__ import annotations

import hashlib
import os
import re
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
            r"(curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^\n|]{0,300}\|\s{0,20}"
            r"(sudo\s{1,20})?((ba|z|da)?sh|iex|pwsh|powershell|python3?|node|Invoke-Expression)\b"
            r"|(iex|Invoke-Expression|eval)\b[^\n]{0,60}(curl|wget|iwr|irm|DownloadString)",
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
    ("hidden-text", STOP, re.compile("[\u202a-\u202e\u2066-\u2069\U000e0000-\U000e007f]")),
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
IMAGES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico"}
# OpenClaw writes these on install, after the review. They are scanned but not fingerprinted.
OPENCLAWS = {".clawhub/origin.json", ".openclaw/source-origin.json"}
MAX_FILES, MAX_BYTES = 400, 1_000_000


@dataclass(frozen=True)
class Finding:
    rule: str
    level: str
    message: str
    file: str = ""
    line: int = 0


def files(folder: Path) -> list[tuple[str, Path]]:
    """Every file and link below `folder`; links are not followed."""
    found = []
    for base, folders, names in os.walk(folder):
        links = [n for n in folders if (Path(base) / n).is_symlink()]
        for name in [*names, *links]:
            path = Path(base) / name
            found.append((path.relative_to(folder).as_posix(), path))
    return sorted(found)


def digest(folder: Path) -> str:
    """One fingerprint for all names and contents, the same on Windows and Linux."""
    total = hashlib.sha256()
    for rel, path in files(folder):
        if rel in OPENCLAWS and not path.is_symlink():
            continue
        body = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
        total.update(f"{rel}\0{hashlib.sha256(body).hexdigest()}\n".encode())
    return total.hexdigest()


def scan(folder: Path) -> list[Finding]:
    listed = files(folder)
    out: list[Finding] = []
    if not (folder / "SKILL.md").is_file():
        out.append(Finding("no-skill-file", STOP, "there is no SKILL.md"))
    if len(listed) > MAX_FILES:
        out.append(Finding("too-many-files", LOOK, f"{len(listed)} files, too many to read"))
    for rel, path in listed:
        if path.is_symlink():
            out.append(Finding("link", STOP, "a link to another place", rel))
            continue
        if path.suffix.lower() in IMAGES:
            continue
        body = path.read_bytes()
        if len(body) > MAX_BYTES:
            out.append(Finding("too-large", LOOK, f"{len(body):,} bytes, too large to read", rel))
            continue
        try:
            text = body.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = "\0"
        if "\0" in text:
            out.append(Finding("not-text", LOOK, "not text, so nobody can read it", rel))
            continue
        if path.suffix.lower() in SCRIPTS or text.startswith("#!"):
            out.append(Finding("script", NOTE, "a program the assistant may run", rel))
        for rule, level, pattern in RULES:
            if hit := pattern.search(text):
                line = text.count("\n", 0, hit.start()) + 1
                shown = ascii(hit.group(0)[:80])
                out.append(Finding(rule, level, shown, rel, line))
    return out
