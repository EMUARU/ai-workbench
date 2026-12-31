"""``python -m ai_workbench.skills``: read skills before they are used (docs/skills.md)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .review import MOVABLE, RISKS, Reviews, through_link
from .scan import digest, scan


def _default_home() -> Path:
    """Asked for only when needed: OpenClaw starts `policy` without the variables it reads."""
    named = os.environ.get("AI_WORKBENCH_SKILLS")
    return Path(named) if named else Path.home() / ".ai-workbench" / "skills"


def _print_scan(folder: Path) -> None:
    for f in scan(folder):
        print(f"  {f.level:4} {f.rule} {f.file}{f':{f.line}' if f.line else ''} {f.message}")
    print(f"  sha {digest(folder)[:12]}")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = argparse.ArgumentParser(prog="python -m ai_workbench.skills")
    parser.add_argument("--home", type=Path, help="where the reviews are kept")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("policy", help="answer one OpenClaw install request on stdin")
    one = commands.add_parser("scan", help="show what to look at in a skill folder")
    one.add_argument("folder", type=Path)
    yes = commands.add_parser("approve", help="record that a skill was read in full")
    yes.add_argument("name")
    yes.add_argument("--folder", type=Path, help="default: the files set aside for reading")
    yes.add_argument("--sha", required=True, help="the fingerprint that was read")
    yes.add_argument("--risk", required=True, choices=RISKS)
    yes.add_argument("--why", required=True, help="what it does, what the findings are for")
    yes.add_argument("--owner-said", default="", help="the owner's own words, for high risk")
    off = commands.add_parser("retire", help="switch off one version; approve takes it back")
    off.add_argument("name")
    off.add_argument("--sha", required=True, help="the fingerprint that was approved")
    off.add_argument("--why", required=True, help="failed twice, not used, no room")
    put = commands.add_parser("install", help="put a skill that was read where OpenClaw finds it")
    put.add_argument("folder", type=Path, help="the downloaded skill, with its SKILL.md")
    put.add_argument("--to", type=Path, required=True, help="for instance <workspace>/skills")
    put.add_argument("--name", default="", help="default: the name of the folder")
    look = commands.add_parser("check", help="find installed skills nobody read, or that changed")
    look.add_argument("roots", type=Path, nargs="+")
    look.add_argument("--move-out", action="store_true", help="put them with the files to read")
    ours = commands.add_parser("approve-bundled", help="record the skills OpenClaw ships")
    ours.add_argument("root", type=Path, help="the skills folder inside the openclaw package")
    args = parser.parse_args(argv)
    reviews = Reviews(args.home or _default_home())
    if args.command == "policy":
        try:
            request = json.loads(sys.stdin.buffer.read(1_000_000))
            answer = reviews.answer(request if isinstance(request, dict) else {})
        except ValueError:
            answer = reviews.answer({})
        print(json.dumps(answer))
        return 0
    try:
        if args.command == "scan":
            _print_scan(args.folder)
            return 0
        if args.command == "approve":
            row = reviews.approve(
                args.name,
                folder=args.folder,
                risk=args.risk,
                why=args.why,
                owner=args.owner_said,
                sha=args.sha,
            )
            print(f"recorded: {row['name']} {row['sha256'][:12]} ({row['risk']} risk)")
            return 0
        if args.command == "retire":
            row = reviews.retire(args.name, args.sha, args.why)
            print(f"switched off: {row['name']} {row['sha256'][:12]}")
            return 0
        if args.command == "install":
            target, old = reviews.install(args.folder, args.to, args.name)
            print(f"installed: {target}" + (f"; the older one is in {old}" if old else ""))
            return 0
        if args.command == "approve-bundled":
            print(f"recorded: {reviews.approve_bundled(args.root)} new or changed")
            return 0
        for root in args.roots:
            if not root.is_dir():
                print(f"not there: {root}")
        bad = reviews.check(args.roots)
        for state, folder in bad:
            print(f"{state}: {folder.name} ({folder})")
            if state in MOVABLE:
                _print_scan(folder)
                if args.move_out and through_link(folder.parent):
                    print("  left there: a link leads to it, so it may belong to another program")
                elif args.move_out:
                    print(f"  moved to {reviews.move_out(folder)}")
        print(f"{len(bad)} skill(s) to read")
        return 1 if bad else 0
    except (ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
