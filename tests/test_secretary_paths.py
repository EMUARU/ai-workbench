"""Every secretary process uses the same files, wherever it was started (#50, #58)."""

from __future__ import annotations

import pytest

from ai_workbench.secretary.config import load_config

FILES = ("state_dir", "commitments_file", "decisions_file", "work_file")


@pytest.fixture
def toml(tmp_path):
    path = tmp_path / "config" / "secretary.toml"
    path.parent.mkdir()
    path.write_text("[paths]\nstate_dir = 'state'\n", encoding="utf-8")
    return path


def test_the_folder_a_command_starts_in_does_not_matter(toml, tmp_path, monkeypatch):
    seen = []
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
        monkeypatch.chdir(tmp_path / name)
        seen.append([getattr(load_config(toml), key) for key in FILES])
    monkeypatch.chdir(toml.parent)
    seen.append([getattr(load_config("secretary.toml"), key) for key in FILES])
    folder = toml.parent
    want = [
        str(folder / "state"),
        str(folder / "secretary/commitments.jsonl"),
        str(folder / "secretary/decisions.jsonl"),
        str(folder / "secretary/work.sqlite3"),
    ]
    assert seen == [want] * 3


def test_absolute_paths_commands_and_empty_ones_stay_as_written(toml):
    toml.write_text(
        "[paths]\nwork_file = 'D:\\data\\w.sqlite3'\nstate_dir = '/srv/state'\n"
        "self_command = 'secretary'\n",
        encoding="utf-8",
    )
    cfg = load_config(toml)
    assert cfg.work_file == "D:\\data\\w.sqlite3" and cfg.state_dir == "/srv/state"
    assert (cfg.gh, cfg.openclaw, cfg.self_command) == ("gh", "openclaw", "secretary")
    assert cfg.incident_dir == cfg.quota_ledger == cfg.route_hints == ""
