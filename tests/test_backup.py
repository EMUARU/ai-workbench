"""The daily copy can be restored, uploads only when switched on, and never leaks (#58)."""

from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.doctor.system import CmdResult, RealSystem
from ai_workbench.secretary import backup, cli, sources
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.prep import locked
from ai_workbench.secretary.work import WorkStore

NOW = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)


class Machine(RealSystem):
    """Real git; ``gh`` and the clock are ours."""

    def __init__(self, private="true"):
        self.private, self.ran, self.time = private, [], NOW

    def now(self):
        return self.time

    def run(self, cmd, timeout_s, cwd=None):
        self.ran.append(cmd)
        if cmd[0] == "gh":
            return CmdResult(0, f'{{"isPrivate": {self.private}}}')
        return super().run(cmd, timeout_s, cwd)


def git(folder, *args):
    out = subprocess.run(  # noqa: S603
        ["git", "-C", str(folder), *args],  # noqa: S607
        capture_output=True, text=True, encoding="utf-8", check=True,
    )  # fmt: skip
    return out.stdout.strip()


@pytest.fixture
def cfg(tmp_path):
    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        backup_dir=str(tmp_path / "backups"),
        data_repo=str(tmp_path / "data"),
        work_file=str(tmp_path / "data" / "secretary" / "work.sqlite3"),
        quota_ledger=str(tmp_path / "data" / "ledger" / "quota-daily.csv"),
    )
    WorkStore(cfg.work_file).add("寫報告 — 第一版", [["python", "-V"]], now=NOW)
    return cfg


@pytest.fixture
def repo(cfg, tmp_path):
    """The live folder, on main, one commit behind what is on disk."""
    data, remote = tmp_path / "data", tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)  # noqa: S603, S607
    git(data, "init", "-q", "-b", "main")
    git(data, "config", "user.name", "T")
    git(data, "config", "user.email", "t@example.invalid")
    git(data, "remote", "add", "origin", str(remote))
    (data / ".gitignore").write_text(".env\n", encoding="utf-8")
    (data / "config").mkdir()
    (data / "config" / "a.toml").write_text("x = 1\n", encoding="utf-8")
    git(data, "add", ".gitignore", "config")
    git(data, "commit", "-qm", "start")
    git(data, "push", "-q", "origin", "main")
    cfg.backup_push = True
    return remote


def test_the_copy_and_the_text_both_give_the_record_back(cfg, tmp_path):
    system = Machine()
    ok, note = backup.run(system, cfg)
    assert ok, note
    assert system.ran == []  # uploading is off by default: no git, no network
    want = WorkStore(cfg.work_file).all()
    assert WorkStore(tmp_path / "backups" / "work-2026-12-22.sqlite3").all() == want
    lines, new = tmp_path / "data" / "secretary" / "work-export.jsonl", tmp_path / "new.sqlite3"
    assert cli.run(["backup", "--restore", str(lines), str(new)], system, cfg)[0] == 0
    assert WorkStore(new).all() == want
    code, out = cli.run(["backup", "--restore", str(lines), cfg.work_file], system, cfg)
    assert code == 1 and "不覆蓋" in out
    assert WorkStore(cfg.work_file).all() == want


def test_a_copy_made_during_a_write_is_whole(cfg, tmp_path):
    before = WorkStore(cfg.work_file).all()
    conn = sqlite3.connect(cfg.work_file, isolation_level=None)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("INSERT INTO events (body) VALUES ('half')")
    ok, note = backup.run(Machine(), cfg)
    conn.execute("ROLLBACK")
    conn.close()
    assert ok, note
    assert WorkStore(tmp_path / "backups" / "work-2026-12-22.sqlite3").all() == before


def test_old_copies_go_but_the_newest_and_other_files_stay(cfg, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    for name in ("work-2026-12-08.sqlite3", "work-2026-12-09.sqlite3", "work-2026-02-30.sqlite3"):
        (folder / name).write_text("x", encoding="utf-8")
    backup.run(Machine(), cfg)
    assert {p.name for p in folder.iterdir()} == {
        "work-2026-12-09.sqlite3", "work-2026-12-22.sqlite3", "work-2026-02-30.sqlite3"
    }  # fmt: skip
    backup.drop_old(cfg, NOW.date() + timedelta(days=99))
    assert (folder / "work-2026-12-22.sqlite3").exists()


def test_once_a_day_and_again_after_a_failure(cfg):
    system = Machine()
    assert backup.due(cfg, NOW)
    assert not backup.due(replace(cfg, backup_dir=""), NOW)
    backup.run(system, cfg)
    assert not backup.due(cfg, NOW + timedelta(hours=11))
    assert backup.due(cfg, NOW + timedelta(hours=12))  # midnight in Taipei
    cfg.backup_push, cfg.data_repo = True, ""
    assert backup.run(system, cfg)[0] is False
    assert backup.due(cfg, NOW)


def test_trouble_is_named_in_the_brief(cfg):
    system = Machine()
    assert "還沒有備份" in sources.backups(system, cfg, NOW)[0].title
    assert sources.backups(system, replace(cfg, backup_dir=""), NOW) == []
    backup.run(system, cfg)
    assert sources.backups(system, cfg, NOW) == []
    late = sources.backups(system, cfg, NOW + timedelta(days=3))
    assert "沒有備份" in late[0].title
    cfg.backup_push, cfg.data_repo = True, ""
    backup.run(system, cfg)
    assert "每日備份失敗" in sources.backups(system, cfg, NOW)[0].title


def test_upload_goes_to_its_own_branch_and_leaves_the_live_folder_alone(cfg, repo, tmp_path):
    data = tmp_path / "data"
    (data / "config" / "a.toml").write_text("x = 2\n", encoding="utf-8")
    (data / "config" / ".env").write_text("nope", encoding="utf-8")
    main, status = git(repo, "rev-parse", "main"), git(data, "status", "--porcelain")
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    assert git(repo, "rev-parse", "main") == main == git(data, "rev-parse", "HEAD")
    assert git(data, "branch", "--show-current") == "main"
    assert "config/a.toml" in status and "config/a.toml" in git(data, "status", "--porcelain")
    files = git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")
    assert files == [".gitignore", "config/a.toml", "secretary/work-export.jsonl"]
    assert git(repo, "show", "laptop:config/a.toml") == "x = 2"

    first = git(repo, "rev-parse", "laptop")
    assert "沒有新的" in backup.run(Machine(), cfg)[1]
    (data / "config" / "a.toml").write_text("x = 3\n", encoding="utf-8")
    assert backup.run(Machine(), cfg)[0]
    assert git(repo, "rev-parse", "laptop~1") == first  # added on top, never forced


@pytest.mark.parametrize("private", ["false", "null"])
def test_a_repo_that_is_not_private_gets_nothing(cfg, repo, private):
    system = Machine(private)
    ok, note = backup.run(system, cfg)
    assert not ok and "私有" in note
    assert git(repo, "branch", "--list", "laptop") == ""


@pytest.mark.parametrize("text", ["k = 'ghp_" + "a" * 36 + "'", "ntfy_token = 'x'"])
def test_text_that_looks_like_a_sign_in_is_not_uploaded(cfg, repo, tmp_path, text):
    (tmp_path / "data" / "config" / "a.toml").write_text(text, encoding="utf-8")
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "登入資料" in note and text not in note
    assert git(repo, "branch", "--list", "laptop") == ""


def test_a_link_to_another_folder_is_not_followed(cfg, repo, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    link = tmp_path / "data" / "config" / "link"
    if sys.platform == "win32":  # a junction needs no special rights
        _winapi = __import__("_winapi")
        _winapi.CreateJunction(str(tmp_path / "elsewhere"), str(link))
    else:
        link.symlink_to(tmp_path / "elsewhere")
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "連結" in note
    assert git(repo, "branch", "--list", "laptop") == ""


@pytest.mark.parametrize("rules", [".git/info/exclude", ".gitignore"])
def test_files_ignored_only_on_the_laptop_stay_there(cfg, repo, tmp_path, rules):
    data = tmp_path / "data"
    with (data / rules).open("a", encoding="utf-8") as fh:  # not committed
        fh.write("\n/config/private.txt\n")
    (data / "config" / "private.txt").write_text("PASSWORD=correct-horse", encoding="utf-8")
    (data / "config" / "新設定.toml").write_text("y = 1\n", encoding="utf-8")
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    files = git(repo, "ls-tree", "-r", "-z", "--name-only", "laptop").split("\0")
    assert "config/private.txt" not in files and "config/新設定.toml" in files


def test_an_exception_made_only_on_the_laptop_is_uploaded(cfg, repo, tmp_path):
    data = tmp_path / "data"
    (data / ".gitignore").write_text("/config/b*.toml\n", encoding="utf-8")
    git(data, "commit", "-qam", "ignore")
    git(data, "push", "-q", "origin", "main")
    with (data / ".gitignore").open("a", encoding="utf-8") as fh:  # not committed
        fh.write("!/config/b1.toml\n")
    for name in ("b1.toml", "b2.toml"):
        (data / "config" / name).write_text("z = 1\n", encoding="utf-8")
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    files = git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")
    assert "config/b1.toml" in files and "config/b2.toml" not in files


def test_a_file_deleted_on_the_laptop_leaves_the_branch(cfg, repo, tmp_path):
    (tmp_path / "data" / "config" / "a.toml").unlink()
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    assert "config/a.toml" not in git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")


def test_a_repo_without_the_four_folders_uploads_nothing(cfg, repo, tmp_path):
    data = tmp_path / "data"
    (data / "config").rename(data / "other")
    (data / "secretary").rename(tmp_path / "gone")
    cfg.quota_ledger = str(tmp_path / "ledger" / "quota-daily.csv")
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "沒有要上傳的資料夾" in note
    assert git(repo, "branch", "--list", "laptop") == ""


def test_a_folder_deleted_on_the_laptop_leaves_the_branch(cfg, repo, tmp_path):
    assert backup.run(Machine(), cfg)[0]
    (tmp_path / "data" / "config" / "a.toml").unlink()
    (tmp_path / "data" / "config").rmdir()
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    files = git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")
    assert files == [".gitignore", "secretary/work-export.jsonl"]


def test_a_work_record_that_disappeared_is_a_failure(cfg, repo, tmp_path):
    assert backup.run(Machine(), cfg)[0]
    before = git(repo, "rev-parse", "laptop")
    for path in (tmp_path / "data" / "secretary").iterdir():
        path.unlink()
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "不見了" in note
    assert git(repo, "rev-parse", "laptop") == before


def test_no_work_record_yet_is_fine(cfg, tmp_path):
    cfg.work_file = str(tmp_path / "data" / "ledger" / "none.sqlite3")
    ok, note = backup.run(Machine(), cfg)
    assert ok and "還沒有工作紀錄" in note


@pytest.mark.parametrize("text", ['ntfy_token = "x1"', "ntfy_token = 'x1'", '{"ntfy_token": "x1"}'])
def test_a_sign_in_inside_the_work_record_is_not_uploaded(cfg, repo, text):
    WorkStore(cfg.work_file).add(text, [["python", "-V"]], now=NOW)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "登入資料" in note
    assert git(repo, "branch", "--list", "laptop") == ""


def test_an_upload_without_the_work_record_is_a_failure(cfg, repo, tmp_path):
    (tmp_path / "data" / "secretary" / ".gitignore").write_text("*.jsonl\n", encoding="utf-8")
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "工作紀錄沒有排進" in note
    cfg.work_file = str(tmp_path / "other" / "work.sqlite3")
    WorkStore(cfg.work_file).add("x", [["python", "-V"]], now=NOW)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "不在 data_repo" in note


def test_a_git_setting_cannot_send_it_elsewhere(cfg, repo, tmp_path, monkeypatch):
    other = tmp_path / "public.git"
    git(tmp_path, "init", "-q", "--bare", str(other))
    settings = tmp_path / "gitconfig"
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(settings))
    git(tmp_path, "config", "--global", f"url.{other}.pushInsteadOf", str(repo))
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "別的位址" in note
    assert git(other, "branch", "--list") == git(repo, "branch", "--list", "laptop") == ""


def test_the_first_upload_makes_the_branch_even_with_nothing_new(cfg, repo, tmp_path):
    backup.run(Machine(), replace(cfg, backup_push=False))
    data = tmp_path / "data"
    git(data, "add", "secretary/work-export.jsonl")
    git(data, "commit", "-qm", "same")
    git(data, "push", "-q", "origin", "main")
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    assert git(repo, "rev-parse", "laptop") == git(repo, "rev-parse", "main")


def test_one_backup_at_a_time(cfg, tmp_path):
    with locked(tmp_path / "state" / "backup"):
        ok, note = backup.run(Machine(), cfg)
    assert not ok and "正在跑" in note
    assert backup.last(cfg) == {}


def test_a_work_record_somebody_holds_does_not_hang_the_watcher(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "COPY_S", 0.5)
    conn = sqlite3.connect(cfg.work_file, isolation_level=None)
    conn.execute("BEGIN EXCLUSIVE")
    try:
        with pytest.raises(backup.BackupError, match="占用"):
            backup._copy(tmp_path / "data" / "secretary" / "work.sqlite3", tmp_path / "c.sqlite3")
    finally:
        conn.close()


@pytest.mark.parametrize(
    "rows", [[{"seq": 1, "body": "a"}] * 2, [{"seq": 1}], [3], [{"seq": None, "body": "a"}]]
)
def test_a_bad_export_leaves_no_file_behind(cfg, tmp_path, rows):
    lines, new = tmp_path / "bad.jsonl", tmp_path / "r" / "new.sqlite3"
    new.parent.mkdir()
    lines.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    code, out = cli.run(["backup", "--restore", str(lines), str(new)], Machine(), cfg)
    assert code == 1 and "還原失敗" in out
    assert list(new.parent.iterdir()) == []


def test_any_row_number_sqlite_allows_comes_back(tmp_path):
    rows = [(-(2**63), "a"), (-1, "b"), (0, "c"), (2**63 - 1, "d")]
    lines, new = tmp_path / "x.jsonl", tmp_path / "x.sqlite3"
    lines.write_text("".join(json.dumps({"seq": s, "body": b}) + "\n" for s, b in rows), "utf-8")
    assert backup.restore(lines, new) == 4
    assert backup._rows(new) == rows


def test_settings_are_read(tmp_path):
    path = tmp_path / "s.toml"
    assert SecretaryConfig().backup_push is False
    path.write_text(
        "[paths]\nbackup_dir = 'b'\ndata_repo = 'd'\n[backup]\nbackup_keep_days = 3\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert (cfg.backup_dir, cfg.data_repo) == (str(tmp_path / "b"), str(tmp_path / "d"))
    assert cfg.backup_keep_days == 3
    assert cfg.backup_push is False
