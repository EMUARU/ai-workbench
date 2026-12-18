"""Agent config files follow the Digital Agency guidebook §2.1 (issue #71)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 200  # guidebook §2.1.2 (2)


def _lines(name: str) -> list[str]:
    return (ROOT / name).read_text(encoding="utf-8").splitlines()


def test_agents_md_is_short_enough():
    assert len(_lines("AGENTS.md")) < MAX_LINES


def test_claude_md_imports_agents_md_first_and_is_short():
    lines = [line for line in _lines("CLAUDE.md") if line.strip()]
    assert lines[0].strip() == "@AGENTS.md"
    assert len(_lines("CLAUDE.md")) < MAX_LINES


def test_agents_md_has_the_required_sections():
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    for heading in (
        "## 指令",
        "## 測試與品質",
        "## 安全",
        "## 不能做的事",
        "## 改動前一定要確認的地方",
        "## 停止規則",
        "## 分支與 PR",
    ):
        assert heading in text, heading


def test_every_repo_path_in_backticks_exists():
    # catches paths written relative to the wrong folder (Codex review of #73)
    import re

    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    paths = [p for p in re.findall(r"`((?:src|scripts|docs|skills|tests)/[^`\s]*)`", text)]
    assert paths
    assert [p for p in paths if not (ROOT / p).exists()] == []


def test_paths_named_as_critical_logic_exist():
    for rel in (
        "src/ai_workbench/router/policy.py",
        "src/ai_workbench/router/lane.py",
        "src/ai_workbench/router/dispatch.py",
        "src/ai_workbench/router/outcomes.py",
        "src/ai_workbench/router/ledger.py",
        "src/ai_workbench/router/guarded.py",
        "src/ai_workbench/router/usage.py",
        "src/ai_workbench/router/attribution.py",
        "src/ai_workbench/secretary/orders.py",
        "src/ai_workbench/secretary/engine.py",
        "src/ai_workbench/scopes",
    ):
        assert (ROOT / rel).exists(), rel


def test_personal_agent_settings_are_ignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert "CLAUDE.local.md" in ignored
    assert ".claude/settings.local.json" in ignored
