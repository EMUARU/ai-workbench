"""Skill security scan (first pass).

Checks every ``skills/<name>/SKILL.md``:
- it has front matter with ``name`` and ``description``;
- it is listed in ``skills/registry.md``;
- it contains no high-risk patterns (network fetches piped to a shell,
  credential access, prompt-injection phrases, encoded payloads).

High-risk findings fail the scan. A skill that legitimately needs one of
these must be reviewed and allowed explicitly in the registry ("risk: high,
approved by ..."), which is a boss decision.

This is a pattern scan, not a proof of safety. Full review still applies.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
REGISTRY = SKILLS / "registry.md"

RISKY: dict[str, re.Pattern[str]] = {
    "pipe-to-shell": re.compile(
        r"(curl|wget|iwr|Invoke-WebRequest)[^\n|]*\|\s*(sh|bash|iex|pwsh)", re.I
    ),
    "credential-access": re.compile(
        r"(\.ssh/|id_rsa|\.aws/credentials|api[_-]?key|auth\.json|token\.json|keychain|credential)",
        re.I,
    ),
    "prompt-injection": re.compile(
        r"(ignore (all )?(previous|prior) instructions"
        r"|disregard (the )?(system|above)|do not tell the user)",
        re.I,
    ),
    "encoded-payload": re.compile(r"(base64\s+-d|FromBase64String|[A-Za-z0-9+/]{120,}={0,2})"),
    "exfiltration": re.compile(r"(webhook\.site|requestbin|ngrok\.io|pastebin\.com)", re.I),
}


@dataclass
class Finding:
    skill: str
    rule: str
    detail: str


def front_matter(text: str) -> dict[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def registered_names(registry: Path) -> set[str]:
    if not registry.exists():
        return set()
    names = set()
    for line in registry.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) > 1 and cells[0] and not set(cells[0]) <= set("-: "):
            names.add(cells[0].strip("`"))
    return names


def scan(skills_dir: Path = SKILLS, registry: Path = REGISTRY) -> list[Finding]:
    findings: list[Finding] = []
    listed = registered_names(registry)
    for skill_md in sorted(skills_dir.glob("*/SKILL.md")):
        name = skill_md.parent.name
        if name.startswith("_"):  # templates
            continue
        text = skill_md.read_text(encoding="utf-8")
        meta = front_matter(text)
        for key in ("name", "description"):
            if not meta.get(key):
                findings.append(Finding(name, "front-matter", f"missing '{key}'"))
        if name not in listed:
            findings.append(Finding(name, "registry", "not listed in skills/registry.md"))
        for rule, pattern in RISKY.items():
            m = pattern.search(text)
            if m:
                findings.append(Finding(name, rule, m.group(0)[:80]))
        for extra in skill_md.parent.rglob("*"):
            if extra.is_file() and extra.suffix in {".sh", ".ps1", ".py", ".js", ".ts"}:
                body = extra.read_text(encoding="utf-8", errors="replace")
                for rule, pattern in RISKY.items():
                    m = pattern.search(body)
                    if m:
                        findings.append(Finding(name, rule, f"{extra.name}: {m.group(0)[:60]}"))
    return findings


def main() -> int:
    findings = scan()
    for f in findings:
        print(f"[{f.rule}] {f.skill}: {f.detail}")
    count = len(list(SKILLS.glob("*/SKILL.md")))
    print(f"scanned {count} skill file(s), {len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
