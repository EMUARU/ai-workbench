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

from ai_workbench.secretary import backup, cli, sources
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


def writable(delete, path, _):
    """Git's files are read-only, and Windows does not delete such files."""
    os.chmod(path, 0o700)
    delete(path)


def test_the_laptop_is_gone_and_the_memory_comes_back(mine, repo, tmp_path):  # noqa: F811
    ok, note = backup.run(Machine(), mine)
    assert ok and "general、private" in note, note
    in_password_manager = Path(mine.memory_key).read_text(encoding="utf-8").strip()[-68:]
    for gone in ("general", "private", "keys", "data", "state", "backups"):
        shutil.rmtree(tmp_path / gone, onexc=writable)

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


def test_wrong_settings_are_told_and_keep_the_rest_working(mine, repo, tmp_path):  # noqa: F811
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


def lose_the_laptop(cfg, tmp_path):  # noqa: F811
    """A new computer: the work record is back, the memory is not."""
    shutil.rmtree(sealed(cfg, "general").parent)
    for file in cfg.memory_files.values():
        shutil.rmtree(Path(file).parent)


@pytest.mark.parametrize("state", ["key", "no key", "new key", "new facts", "not set"])
def test_a_new_computer_does_not_take_away_the_uploaded_memory(mine, repo, tmp_path, state):  # noqa: F811
    backup.run(Machine(), mine)
    names = [f"laptop:secretary/memory/{s}.sealed" for s in ("general", "private")]
    before = [git(repo, "show", n) for n in names]
    lose_the_laptop(mine, tmp_path)
    if "no key" in state or "new key" in state:
        Path(mine.memory_key).unlink()
    if state == "new key":
        mb.new_key(mine)
    if state in ("new key", "new facts"):
        for file in map(Path, mine.memory_files.values()):
            file.parent.mkdir()
            file.write_text("# 事實\n\n- 新：1\n", encoding="utf-8")
            file.with_name(mb.LOG).write_text('{"new": 1}\n', encoding="utf-8")
    config = Path(mine.data_repo) / "config" / "a.toml"
    config.write_text("x = 9\n", encoding="utf-8")
    now = replace(mine, memory_files={}) if state == "not set" else mine
    ok, note = backup.run(Machine(), now)
    # The private scope had no log, so nothing tells a new one from the old.
    same = 1 if state == "new facts" else 2
    assert not ok and "先還原" in note
    assert [git(repo, "show", n) for n in names][:same] == before[:same]
    assert git(repo, "show", "laptop:config/a.toml") == "x = 9"
    if state == "key":  # nothing here to replace it with: a slip, not a wish
        assert not backup.run(Machine(), now, replace_memory=True)[0]
        assert [git(repo, "show", n) for n in names] == before
    if state == "new facts":
        assert backup.run(Machine(), now, replace_memory=True)[0]
        assert git(repo, "show", names[0]) != before[0]


def test_memory_begun_again_does_not_replace_the_backup_but_others_go_on(mine):
    backup.run(Machine(), mine)
    before = {s: sealed(mine, s).read_text(encoding="utf-8") for s in ("general", "private")}
    general, private = map(Path, mine.memory_files.values())
    general.write_text("# 事實\n\n- 新：1\n", encoding="utf-8")
    general.with_name(mb.LOG).write_text('{"new": 1}\n', encoding="utf-8")
    private.write_text(PRIVATE + "- 新：1\n", encoding="utf-8")
    ok, note = backup.run(Machine(), mine)
    assert not ok and "general 的記憶少了" in note
    assert sealed(mine, "general").read_text(encoding="utf-8") == before["general"]
    assert sealed(mine, "private").read_text(encoding="utf-8") != before["private"]
    soon, later = (Machine().now() + backup.timedelta(minutes=m) for m in (30, 61))
    assert not backup.due(mine, soon) and backup.due(mine, later)
    general.with_name(mb.LOG).write_text('{"a": 1}\n{"b": 2}\n', encoding="utf-8")
    assert backup.run(Machine(), mine)[0]


def test_a_key_saved_by_a_windows_editor_works_and_a_broken_one_stops_only_memory(mine):
    file = Path(mine.memory_key)
    text, key = file.read_text(encoding="utf-8"), mb.load_key(mine)
    for encoding in ("utf-16", "utf-8-sig", "cp950"):
        file.write_bytes(text.replace("\n", "\r\n").encode(encoding))
        assert mb.load_key(mine) == key, encoding
    file.write_bytes(b"\xff\xfe\xff")
    ok, note = backup.run(Machine(), mine)
    assert not ok and "鑰匙不對" in note and "工作紀錄已備份" in note


def test_the_owner_hears_until_the_second_key_is_there(mine):
    assert "第二把鑰匙" in backup.run(Machine(), mine)[1]
    assert any("鑰匙" in i.title for i in sources.backups(Machine(), mine, Machine().now()))
    assert mb.check_key(mine, Path(mine.memory_key).read_text(encoding="utf-8"))
    assert "第二把鑰匙" not in backup.run(Machine(), mine)[1]
    assert sources.backups(Machine(), mine, Machine().now()) == []


def test_show_opens_notepad_with_the_right_file(mine, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(mb.subprocess, "Popen", opened.append)
    monkeypatch.setenv("SYSTEMROOT", str(tmp_path))
    assert cli.run(["memory-key", "show"], Machine(), mine)[0] == 1 and not opened
    (tmp_path / "System32").mkdir()
    (tmp_path / "System32" / "notepad.exe").touch()
    assert cli.run(["memory-key", "show"], Machine(), mine)[0] == 0
    assert opened == [[str(tmp_path / "System32" / "notepad.exe"), mine.memory_key]]


def begin_again(cfg):  # noqa: F811
    for file in map(Path, cfg.memory_files.values()):
        file.parent.mkdir(exist_ok=True)
        file.write_text("# 事實\n\n- 新：1\n", encoding="utf-8")
        file.with_name(mb.LOG).write_text('{"new": 1}\n', encoding="utf-8")


def test_restoring_after_a_fresh_start_goes_on_by_itself(mine, repo, tmp_path):  # noqa: F811
    # The steps of docs/secretary.md, with a daily run in between.
    log = Path(mine.memory_files["private"]).with_name(mb.LOG)
    log.write_text('{"p": 1}\n', encoding="utf-8")
    backup.run(Machine(), mine)
    clone = tmp_path / "restored"
    subprocess.run(["git", "clone", "-q", "-b", "laptop", str(repo), str(clone)], check=True)  # noqa: S607
    lose_the_laptop(mine, tmp_path)
    begin_again(mine)
    backup.run(Machine(), mine)  # refused in the repo, but it leaves a small copy here
    for scope, file in mine.memory_files.items():
        folder = Path(file).parent
        args = [str(clone / "secretary" / "memory" / f"{scope}.sealed"), str(folder)]
        assert cli.run(["backup", "--restore-memory", *args], Machine(), mine)[0] == 1
        shutil.rmtree(folder)
        assert cli.run(["backup", "--restore-memory", *args], Machine(), mine)[0] == 0
    ok, note = backup.run(Machine(), mine)
    assert ok, note
    with Path(mine.memory_files["general"]).with_name(mb.LOG).open("a", encoding="utf-8") as fh:
        fh.write('{"b": 2}\n')
    assert backup.run(Machine(), mine)[0]


@pytest.mark.parametrize("gone", ["memory", "key"])
def test_the_override_needs_a_memory_sealed_now(mine, repo, tmp_path, gone):  # noqa: F811
    backup.run(Machine(), mine)
    names = [f"laptop:secretary/memory/{s}.sealed" for s in ("general", "private")]
    before = git(repo, "show", names[0])
    lose_the_laptop(mine, tmp_path)
    begin_again(mine)
    backup.run(Machine(), mine)
    if gone == "memory":
        for file in map(Path, mine.memory_files.values()):
            shutil.rmtree(file.parent)
    else:
        Path(mine.memory_key).unlink()
    ok, _ = backup.run(Machine(), mine, replace_memory=True)
    assert not ok and git(repo, "show", names[0]) == before


def test_when_node_does_not_run_the_old_backup_stays(mine):
    backup.run(Machine(), mine)
    before = sealed(mine, "general").read_text(encoding="utf-8")
    broken = replace(mine, node=str(Path(mine.state_dir) / "no-node"))
    assert not mb.may_replace(broken, before, before + " ")
    with pytest.raises(mb.NoNodeError):
        mb._held(broken.node, mb.load_key(mine), sealed(mine, "general"))


def test_memory_inside_the_uploaded_repo_is_not_sent_in_plain_text(mine, repo):  # noqa: F811
    inside = Path(mine.data_repo) / "config" / "facts.md"
    inside.write_text(GENERAL, encoding="utf-8")
    ok, note = backup.run(Machine(), replace(mine, memory_files={"general": str(inside)}))
    assert not ok and "沒加密" in note
    assert "laptop" not in git(repo, "branch", "--list", "laptop")


def test_trouble_with_the_work_record_does_not_keep_memory_from_its_backup(mine):
    backup.run(Machine(), mine)
    before = sealed(mine, "private").read_text(encoding="utf-8")
    Path(mine.memory_files["private"]).write_text(PRIVATE + "- 新：1\n", encoding="utf-8")
    Path(mine.work_file).unlink()
    assert not backup.run(Machine(), mine)[0]
    assert sealed(mine, "private").read_text(encoding="utf-8") != before


def test_a_restore_keeps_a_local_backup_that_holds_more(mine, repo, tmp_path):  # noqa: F811
    backup.run(Machine(), mine)
    old = tmp_path / "old.sealed"
    shutil.copy(sealed(mine, "general"), old)
    facts = Path(mine.memory_files["general"])
    facts.with_name(mb.LOG).write_text('{"a": 1}\n{"b": 2}\n', encoding="utf-8")
    mb.backup(mine)
    newer = sealed(mine, "general").read_text(encoding="utf-8")
    for want in ("memory-general-1.sealed", None):
        shutil.rmtree(facts.parent)
        _, kept = mb.restore(mine, old, facts.parent)
        assert (kept and kept.name) == want
    assert (Path(mine.state_dir) / "memory-general-1.sealed").read_text(encoding="utf-8") == newer


def test_the_sealed_files_may_move_with_the_work_record(mine, repo):  # noqa: F811
    backup.run(Machine(), mine)
    there = Path(mine.data_repo) / "ledger" / "work.sqlite3"
    there.parent.mkdir(exist_ok=True)
    shutil.move(mine.work_file, there)
    shutil.rmtree(sealed(mine, "general").parent)
    moved = replace(mine, work_file=str(there))
    ok, note = backup.run(Machine(), moved)
    assert ok, note
    files = git(repo, "ls-tree", "-r", "--name-only", "laptop")
    assert "ledger/memory/general.sealed" in files and "secretary/memory" not in files


@pytest.mark.parametrize("wrong", [["/x/f.md"], "/x/f.md", [], "", 3])
def test_wrong_settings_and_the_override_leave_the_uploaded_memory(mine, repo, wrong):  # noqa: F811
    backup.run(Machine(), mine)
    name = "laptop:secretary/memory/general.sealed"
    before = git(repo, "show", name)
    shutil.rmtree(sealed(mine, "general").parent)
    ok, note = backup.run(Machine(), replace(mine, memory_files=wrong), replace_memory=True)
    assert not ok and "memory_files" in note
    assert git(repo, "show", name) == before
