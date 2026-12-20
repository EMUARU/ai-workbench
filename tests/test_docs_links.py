"""Relative links in the AI usage log and incident docs resolve (issue #71)."""

import re
from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"
LINK = re.compile(r"\]\((?!https?://|#)([^)#]+)")


@pytest.mark.parametrize(
    "name", ["ai-usage-log.md", "incident-response.md", "acceptance/phone-handoff-e2e.md"]
)
def test_relative_links_resolve(name):
    path = DOCS / name
    broken = [
        t for t in LINK.findall(path.read_text(encoding="utf-8")) if not (path.parent / t).exists()
    ]
    assert broken == []
