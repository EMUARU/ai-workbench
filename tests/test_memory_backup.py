"""The memory backup comes back on another computer, and nobody reads it without the key."""

from __future__ import annotations

import getpass
import os
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from test_backup_upload import Machine, cfg, git, repo  # noqa: F401  (fixtures)

from ai_workbench.secretary import backup, cli
from ai_workbench.secretary import memory_backup as mb
from ai_workbench.secretary.config import load_config

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")
GENERAL = "# 記住的事\n\n- 路由器：ASUS BE92U（2026-12-26「換成 BE92U」）\n"
PRIVATE = "# 記住的事\n\n- 看診：每週二（2026-12-26「每週二看診」）\n"


@pytest.fixture
def mine(cfg, tmp_path):  # noqa: F811
    files = {}
    for scope, text in (("general", GENERAL), ("private", PRIVATE)):
        file = tmp_path / scope / "facts" / "facts.md"
        file.parent.mkdir(parents=True)
        file.write_bytes(text.encode())
        files[scope] = str(file)
    (tmp_path / "general" / "facts" / mb.LOG).write_text('{"a": 1}\n', encoding="utf-8")
    cfg.memory_files = files
    cfg.memory_key = str(tmp_path / "keys" / "memory.key")
    mb.new_key(cfg)
    return cfg


def sealed(cfg, scope):  # noqa: F811
    return Path(cfg.work_file).with_name("memory") / f"{scope}.sealed"


def test_the_laptop_is_gone_and_the_memory_comes_back(mine, repo, tmp_path):  # noqa: F811
    ok, note = backup.run(Machine(), mine)
    assert ok and "general、private" in note, note
    in_password_manager = Path(mine.memory_key).read_text(encoding="utf-8").strip()[-68:]
    for gone in ("general", "private", "keys", "data", "state", "backups"):
        shutil.rmtree(tmp_path / gone)

    new = tmp_path / "new"
    subprocess.run(["git", "clone", "-q", "-b", "laptop", str(repo), str(new)], check=True)  # noqa: S607
    (tmp_path / "typed.key").write_text(in_password_manager.lower(), encoding="utf-8")
    other = replace(mine, memory_key=str(tmp_path / "typed.key"), data_repo=str(new))
    for scope, text in (("general", GENERAL), ("private", PRIVATE)):
        args = [str(new / "secretary" / "memory" / f"{scope}.sealed"), str(tmp_path / f"r-{scope}")]
        code, said = cli.run(["backup", "--restore-memory", *args], Machine(), other)
        assert code == 0, said
        assert (tmp_path / f"r-{scope}" / "facts.md").read_bytes() == text.encode()
    assert (tmp_path / "r-general" / mb.LOG).read_text(encoding="utf-8") == '{"a": 1}\n'
    code, said = cli.run(["backup", "--restore-memory", *args], Machine(), other)
    assert code == 1 and "不覆蓋" in said


def test_nothing_readable_leaves_the_laptop(mine, repo):  # noqa: F811
    assert backup.run(Machine(), mine)[0]
    key = Path(mine.memory_key).read_text(encoding="utf-8").split()[-1]
    listed = git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")
    assert "secretary/memory/private.sealed" in listed
    for name in listed:
        text = git(repo, "show", f"laptop:{name}")
        for secret in ("路由器", "BE92U", "看診", key, key[5:20], mb.read_key(key).hex()):
            assert secret not in text, name


def test_unchanged_memory_is_not_sent_again_and_a_change_is(mine, repo):  # noqa: F811
    backup.run(Machine(), mine)
    first = sealed(mine, "general").read_text(encoding="utf-8")
    assert "沒有新的" in backup.run(Machine(), mine)[1]
    assert sealed(mine, "general").read_text(encoding="utf-8") == first
    Path(mine.memory_files["general"]).write_text(GENERAL + "- 鞋：42\n", encoding="utf-8")
    assert "已上傳" in backup.run(Machine(), mine)[1]
    assert sealed(mine, "general").read_text(encoding="utf-8") != first


@pytest.mark.parametrize("lost", ["gone", "empty"])
def test_lost_memory_does_not_replace_the_backup_and_the_rest_goes_on(mine, repo, lost):  # noqa: F811
    backup.run(Machine(), mine)
    before = sealed(mine, "private").read_text(encoding="utf-8")
    file = Path(mine.memory_files["private"])
    file.unlink() if lost == "gone" else file.write_text(" \n", encoding="utf-8")
    config = Path(mine.data_repo) / "config" / "a.toml"
    config.write_text("x = 9\n", encoding="utf-8")
    ok, note = backup.run(Machine(), mine)
    assert not ok and "不見了" in note
    assert sealed(mine, "private").read_text(encoding="utf-8") == before
    assert git(repo, "show", "laptop:config/a.toml") == "x = 9"
    assert git(repo, "show", "laptop:secretary/memory/private.sealed") == before.strip()


def test_a_scope_without_memory_yet_is_not_a_failure(mine):
    Path(mine.memory_files["private"]).unlink()
    ok, note = backup.run(Machine(), mine)
    assert ok and "private 還沒有記憶" in note
    assert not sealed(mine, "private").exists()


def test_a_changed_or_swapped_backup_does_not_open_and_a_damaged_one_is_made_again(mine):
    backup.run(Machine(), mine)
    key = mb.load_key(mine)
    text = sealed(mine, "general").read_text(encoding="utf-8")
    lines = text.split("\n")
    flipped = lines[3][:40] + ("A" if lines[3][40] != "A" else "B") + lines[3][41:]
    for wrong in (
        text.replace("\ngeneral\n", "\nprivate\n"),
        "\n".join([*lines[:3], flipped, *lines[4:]]),
        "\n".join([*lines[:3], ""]),
        "\n".join([*lines[:3], "%%%"]),
        "",
        text.replace("memory 1", "memory 2"),
    ):
        with pytest.raises(mb.MemoryBackupError):
            mb.unseal(NODE, key, wrong)
    sealed(mine, "general").write_text(text[:200], encoding="utf-8")
    assert backup.run(Machine(), mine)[0]
    assert mb.unseal(NODE, key, sealed(mine, "general").read_text("utf-8"))[0] == "general"


def test_the_key(mine, tmp_path, monkeypatch, capsys):
    file = Path(mine.memory_key)
    line = file.read_text(encoding="utf-8").split()[-1]
    key = mb.load_key(mine)
    if os.name == "posix":
        assert file.stat().st_mode & 0o077 == 0
    assert mb.read_key(f" {line.lower().replace('-', ' ')} \n") == key
    swapped = line[:6] + ("A" if line[6] != "A" else "B") + line[7:]
    for wrong in ("", line[:-1], line + "A", swapped, "AIWB-" + "1" * 56):
        with pytest.raises(mb.MemoryBackupError):
            mb.read_key(wrong)
    code, said = cli.run(["memory-key", "new"], Machine(), mine)
    assert code == 1 and mb.load_key(mine) == key  # never replaced
    for typed, want in ((line, 0), (mb._text(b"x" * 32), 1), ("nonsense", 1)):
        monkeypatch.setattr(getpass, "getpass", lambda _, typed=typed: typed)
        code, said = cli.run(["memory-key", "check"], Machine(), mine)
        assert code == want and line not in said
    backup.run(Machine(), mine)
    file.unlink()
    assert "已經有備份" in cli.run(["memory-key", "new"], Machine(), mine)[1]
    ok, note = backup.run(Machine(), mine)
    assert not ok and "找不到" in note
    file.write_text(mb._text(b"x" * 32), encoding="utf-8")
    ok, note = backup.run(Machine(), mine)
    assert not ok and "另一把" in note
    assert line not in capsys.readouterr().out


def test_wrong_settings_are_told_and_keep_the_rest_working(mine, tmp_path):
    for wrong in (
        {"memory_key": ""},
        {"memory_key": str(tmp_path / "data" / "memory.key")},
        {"memory_files": ["a"]},
        {"memory_files": {"general": "facts.md"}},
        {"memory_files": {"../x": str(tmp_path / "x")}},
        {"node": "no-such-node"},
    ):
        ok, note = backup.run(Machine(), replace(mine, **wrong))
        assert not ok and "工作紀錄已備份" in note, wrong
    file = tmp_path / "s.toml"
    text = "[backup]\nmemory_files = { general = 'a' }\n[paths]\nmemory_key = 'k'\nnode = 'n'\n"
    file.write_text(text, encoding="utf-8")
    assert load_config(file).memory_files == {"general": "a"}


def test_names_in_a_backup_cannot_lead_elsewhere(mine, tmp_path):
    for name in ("../a", "/a", "a/b", ".."):
        bad = tmp_path / "bad.sealed"
        bad.write_text(mb.seal(NODE, mb.load_key(mine), "general", {name: "x"}), encoding="utf-8")
        with pytest.raises(mb.MemoryBackupError):
            mb.restore(mine, bad, tmp_path / "out")
    assert not (tmp_path / "out").exists()
