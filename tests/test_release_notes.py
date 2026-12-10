import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
release_notes = importlib.util.module_from_spec(spec)
sys.modules["release_notes"] = release_notes
spec.loader.exec_module(release_notes)

TEXT = """# Changelog

## [Unreleased]

## [0.2.0] - 2027-01-01

- new

## [0.1.0] - 2026-12-10

- first
"""


def test_extracts_one_section():
    assert release_notes.section(TEXT, "0.1.0") == "- first\n"
    assert release_notes.section(TEXT, "0.2.0") == "- new\n"


def test_missing_version_fails():
    with pytest.raises(SystemExit):
        release_notes.section(TEXT, "9.9.9")


def test_current_version_has_changelog_section():
    import tomllib

    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert release_notes.section(release_notes.CHANGELOG.read_text(encoding="utf-8"), version)
