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
        if not re.fullmatch(r"[\w.-]+/[\w./-]+@[0-9a-f]{40}", ref)
    ]
    assert unpinned == []


def test_ci_workflows_have_a_read_only_token():
    # release.yml needs contents: write to tag and publish; every other workflow is read-only.
    for path in WORKFLOWS.glob("*.yml"):
        text = path.read_text(encoding="utf-8")
        top = re.search(r"^permissions:\n((?:  .*\n)+)", text, re.M)
        assert top, f"{path.name} has no top-level permissions block"
        if path.name != "release.yml":
            assert top.group(1).strip() == "contents: read", path.name
            assert "write" not in text, path.name
