"""Acceptance pages: relative links resolve and bound tables match the math (ADR 0021)."""

import re
from pathlib import Path

import pytest

from ai_workbench.evals.bounds import zero_failure_upper_bound

ACCEPTANCE = Path(__file__).resolve().parents[1] / "docs" / "acceptance"
LINK = re.compile(r"\]\((?!https?://|#)([^)#]+)")
BOUND_ROW = re.compile(r"^\| (\d+) \| (\d+)% \|$", re.M)


@pytest.mark.parametrize("path", sorted(ACCEPTANCE.glob("*.md")), ids=lambda p: p.name)
def test_relative_links_resolve(path):
    broken = [t for t in LINK.findall(path.read_text("utf-8")) if not (path.parent / t).exists()]
    assert broken == []


def test_bound_table_matches_formula():
    text = (ACCEPTANCE / "chat-and-research-quality.md").read_text("utf-8")
    rows = BOUND_ROW.findall(text)
    assert len(rows) >= 4
    for n, pct in rows:
        assert round(zero_failure_upper_bound(int(n)) * 100) == int(pct)
