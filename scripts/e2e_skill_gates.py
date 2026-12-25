"""What OpenClaw's own skill gates let through, on a real install (ADR 0029).

    python scripts/e2e_skill_gates.py --openclaw path/to/node_modules/openclaw/openclaw.mjs

Puts skills in a temporary OpenClaw state folder and asks OpenClaw which ones the agent sees.
No Gateway, no sign-in, no model. Run it again after an OpenClaw update: exit code 1 means a
gate behaves differently from what ADR 0029 assumes, for better or worse.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from e2e_per_turn import Lab

APPROVED = "weather"  # ships with OpenClaw
SKILL = "---\nname: {name}\ndescription: not approved\n---\n\n# Test\n"


def checks(lab: Lab):
    """Yields (what ADR 0029 assumes, whether it holds)."""
    workspace = lab.root / "main" / "skills"
    learned = lab.root / "state" / "agents" / "main" / "agent" / "workshop-skills"

    def add(folder: Path, name: str) -> None:
        (folder / name).mkdir(parents=True)
        (folder / name / "SKILL.md").write_text(SKILL.format(name=name), encoding="utf-8")

    def info(name: str) -> dict:
        return json.loads(lab.cli("skills", "info", name, "--agent", "main", "--json"))

    def seen(name: str) -> bool:
        listed = json.loads(lab.cli("skills", "check", "--agent", "main", "--json"))
        return name in json.dumps(listed)

    before = info(APPROVED)
    yield "an approved skill is seen", before["modelVisible"] and before["bundled"]
    add(workspace, "new-name")
    yield "a file with a new name is not seen", not info("new-name")["modelVisible"]
    add(workspace, APPROVED)
    taken = info(APPROVED)
    yield (
        "a file that takes an approved name is seen instead of it",
        taken["modelVisible"] and taken["description"] == "not approved",
    )
    add(learned, "learned")
    yield "a learned skill is seen though it is not on the list", info("learned")["modelVisible"]

    config = json.loads(lab.config.read_text(encoding="utf-8"))
    config["plugins"] = {"entries": {"skill-workshop": {"enabled": False}}}
    lab.config.write_text(json.dumps(config), encoding="utf-8")
    yield "and still with the plugin disabled", info("learned")["modelVisible"]
    there = seen("learned")
    (learned / "learned").rename(lab.root / "moved-out")
    yield "a learned skill that is moved out is gone", there and not seen("learned")

    source = lab.root / "source"
    add(source, "refused")
    policy = lab.root / "policy.mjs"
    answer = {"protocolVersion": 1, "decision": "block", "reason": "not in the registry"}
    policy.write_text(f"console.log({json.dumps(json.dumps(answer))})\n", encoding="utf-8")
    policy.chmod(0o600)
    config = json.loads(lab.config.read_text(encoding="utf-8"))
    run = {"source": "exec", "command": str(Path(lab.base[0]).resolve()), "args": [str(policy)]}
    config["security"] = {"installPolicy": {"enabled": True, "exec": run}}
    lab.config.write_text(json.dumps(config), encoding="utf-8")
    try:
        lab.cli("skills", "install", str(source / "refused"), "--agent", "main")
        said = "installed"
    except RuntimeError as e:
        said = str(e)
    refused = "not in the registry" in said and not (workspace / "refused").exists()
    yield "the install policy stops an install", refused


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    args = p.parse_args()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="skill-gates-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        lab.write_config(1)  # no model server: nothing here calls a model
        config = json.loads(lab.config.read_text(encoding="utf-8"))
        config["agents"]["defaults"]["skills"] = [APPROVED]
        lab.config.write_text(json.dumps(config), encoding="utf-8")
        for name, ok in checks(lab):
            failed += not ok
            print(f"{'ok  ' if ok else 'FAIL'} {name}", flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
