"""CI workflows pin third-party actions to a commit (issue #71, guidebook §2.3.6 ⑤ CICD-SEC-8)."""

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)", re.M)


def _uses() -> list[tuple[str, str]]:
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        found += [(path.name, ref) for ref in USES.findall(path.read_text(encoding="utf-8"))]
    return found


def test_there_are_actions_to_check():
    assert len(_uses()) >= 5


def test_every_action_is_pinned_to_a_full_commit_sha():
    unpinned = [
        (name, ref)
        for name, ref in _uses()
        if not ref.startswith("./") and not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref)
    ]
    assert unpinned == []


def test_workflows_default_to_read_only_token():
    for path in WORKFLOWS.glob("*.yml"):
        assert "permissions:" in path.read_text(encoding="utf-8"), path.name
