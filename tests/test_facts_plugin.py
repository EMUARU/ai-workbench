"""Runs the facts plugin's own tests, and holds its measured recall (docs/facts.md)."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from ai_workbench.scopes import sensitive

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugins" / "facts"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def node(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [NODE, *args], capture_output=True, text=True, encoding="utf-8", timeout=60
    )


@needs_node
def test_plugin_unit_tests():
    r = node("--test", str(ROOT / "tests" / "facts.test.mjs"))
    assert r.returncode == 0, r.stdout + r.stderr


@needs_node
def test_recall_on_the_questions_it_was_not_tuned_on():
    r = node(str(ROOT / "scripts" / "eval_facts.mjs"))
    held = json.loads(r.stdout)["held"]
    # Measured 2026-12-26: 24 of 37 came along, 37 of 37 after a lookup, 70 characters.
    assert held["needs"] == 37
    assert held["came"] >= 24
    assert held["afterLookup"] == 37
    assert held["needless"] == 0
    assert held["characters"] <= 80


@needs_node
def test_owner_command_line(tmp_path):
    file = tmp_path / "facts.md"
    file.write_text("# 事實\n\n## 家裡\n- 貓 = 叫麻糬 <!-- 2026-12-26 -->\n", encoding="utf-8")
    cli = str(PLUGIN / "cli.mjs")
    assert json.loads(node(cli, "list", str(file)).stdout)[0]["text"] == "叫麻糬"
    assert node(cli, "move", str(file), "貓", "專案：貓").returncode == 0
    assert "## 專案：貓\n- 貓 = 叫麻糬" in file.read_text(encoding="utf-8")
    assert node(cli, "undo", str(file), "貓").returncode == 0
    assert node(cli, "undo", str(file), "狗").returncode == 1
    assert node(cli, "what").returncode == 2


def test_private_words_are_the_ones_the_scan_uses():
    words = json.loads((PLUGIN / "private-words.json").read_text(encoding="utf-8"))
    assert words == sensitive.CATEGORIES


def test_manifest_matches_the_package():
    package = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
    manifest = json.loads((PLUGIN / "openclaw.plugin.json").read_text(encoding="utf-8"))
    assert manifest["id"] == package["name"] == "facts"
    assert "dependencies" not in package
    assert manifest["contracts"]["tools"] == ["facts"]
