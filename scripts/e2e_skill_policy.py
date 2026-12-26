"""End-to-end check of the skill gate on a real OpenClaw install (docs/skills.md).

    python scripts/e2e_skill_policy.py --openclaw path/to/node_modules/openclaw/openclaw.mjs

Installs a local test skill into a temporary workspace. No real settings or sign-ins are used.
Exit code 0: every check passed.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from e2e_per_turn import Lab

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ai_workbench.skills.review import Reviews  # noqa: E402
from ai_workbench.skills.scan import digest  # noqa: E402

SKILL = "---\nname: rain\ndescription: Use when the owner asks about rain.\n---\nLook outside.\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--openclaw", required=True)
    parser.add_argument("--node", default=shutil.which("node"))
    args = parser.parse_args()
    root = Path(tempfile.mkdtemp(prefix="skill-policy-"))
    lab, reviews, failed = Lab(args.node, args.openclaw, root), Reviews(root / "reviews"), []

    def check(what: str, good: bool, seen: object = "") -> None:
        print("ok  " if good else "FAIL", what, "" if good else f": {str(seen)[-600:]}")
        if not good:
            failed.append(what)

    def install(*more: str) -> str:
        try:
            return lab.cli("skills", "install", str(source), "--agent", "main", *more)
        except RuntimeError as error:
            return f"STOPPED {error}"

    try:
        lab.write_config(1)
        data = json.loads(lab.config.read_text(encoding="utf-8"))
        python = str(Path(sys.executable).resolve())
        data["security"] = {
            "installPolicy": {
                "enabled": True,
                "targets": ["skill"],
                "exec": {
                    "source": "exec",
                    "command": python,
                    "args": ["-m", "ai_workbench.skills", "--home", str(reviews.home), "policy"],
                    "env": {"PYTHONPATH": str(ROOT / "src")},
                },
            }
        }
        lab.config.write_text(json.dumps(data), encoding="utf-8")
        source, installed = root / "rain", root / "main" / "skills" / "rain"
        source.mkdir()
        (source / "SKILL.md").write_text(SKILL, encoding="utf-8")

        aside = reviews.place("rain", digest(source))
        out = install()
        check("a skill nobody read is stopped", out.startswith("STOPPED"), out)
        check("the assistant is told what to do", "Read every file" in out, out)
        check("the files wait to be read", (aside / "SKILL.md").is_file())
        out = install("--force", "--acknowledge-install-policy-warning")
        check("no flag gets around it", out.startswith("STOPPED") and not installed.exists(), out)
        reviews.approve(
            "rain",
            folder=None,
            risk="low",
            why="words only: look outside",
            owner="",
            sha=digest(aside),
        )
        out = install()
        check("after it was read it installs", (installed / "SKILL.md").is_file(), out)
        check("what is installed is what was read", reviews.check([installed.parent]) == [])
        (source / "SKILL.md").write_text(SKILL + "And more.\n", encoding="utf-8")
        out = install("--force")
        check("new content is stopped again", out.startswith("STOPPED"), out)
        check("the old one stays", "And more" not in (installed / "SKILL.md").read_text("utf-8"))
        shutil.copytree(installed, installed.parent / "straight-in")
        found = [(state, f.name) for state, f in reviews.check([installed.parent])]
        check("one written straight in is found", found == [("unread", "straight-in")], found)
        seen = '"straight-in"' in lab.cli("skills", "list", "--agent", "main", "--json")
        reviews.move_out(installed.parent / "straight-in")
        after = lab.cli("skills", "list", "--agent", "main", "--json")
        gone = '"straight-in"' not in after and '"rain"' in after
        check("moved out, OpenClaw no longer sees it", gone, (seen, after[-300:]))
    finally:
        shutil.rmtree(root, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
