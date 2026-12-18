"""docs/testing.md only names test suites that exist (issue #71)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_every_suite_named_in_the_pyramid_exists():
    text = (ROOT / "docs" / "testing.md").read_text(encoding="utf-8")
    names = set(re.findall(r"`(test_\w+)`", text))
    assert names, "the pyramid table should name suites"
    missing = sorted(n for n in names if not (ROOT / "tests" / f"{n}.py").exists())
    assert missing == []


def test_pr_template_asks_for_the_ai_usage_record():
    text = (ROOT / ".github" / "PULL_REQUEST_TEMPLATE.md").read_text(encoding="utf-8")
    for field in ("作者模型", "輸入資料等級", "改動規模", "審查模型"):
        assert field in text, field
