"""Skill security scan (first pass).

Checks every ``skills/<name>/SKILL.md``:
- it has front matter with ``name`` and ``description``;
- it is listed in ``skills/registry.md``;
- it contains nothing that ``ai_workbench.skills.scan`` says must be looked at (the same
  rules that outside skills go through, docs/skills.md).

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
sys.path.insert(0, str(ROOT / "src"))  # runs without installing the package

from ai_workbench.skills.scan import NOTE  # noqa: E402
from ai_workbench.skills.scan import scan as scan_folder  # noqa: E402

SKILLS = ROOT / "skills"
REGISTRY = SKILLS / "registry.md"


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
        for f in scan_folder(skill_md.parent):
            if f.level != NOTE:
                findings.append(Finding(name, f.rule, f"{f.file}:{f.line} {f.message}"))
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
