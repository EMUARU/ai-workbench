"""The daily upload goes only to the private repo, complete, and without sign-ins (#58)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import replace
from datetime import UTC, datetime

import pytest

from ai_workbench.doctor.system import CmdResult, RealSystem
from ai_workbench.secretary import backup
from ai_workbench.secretary.config import SecretaryConfig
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


def test_lock_and_half_written_files_of_the_ledger_stay_79(cfg, repo, tmp_path):
    ledger = tmp_path / "data" / "ledger"
    ledger.mkdir()
    for name in ("quota-daily.csv", "quota-daily.csv.lock", "quota-daily.csv.12.tmp"):
        (ledger / name).write_text("date\n", encoding="utf-8")
    assert backup.run(Machine(), cfg)[0]
    files = git(repo, "ls-tree", "-r", "--name-only", "laptop", "ledger").split("\n")
    assert files == ["ledger/quota-daily.csv"]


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


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le", "utf-8-sig"])
def test_a_sign_in_in_a_windows_text_file_is_not_uploaded(cfg, repo, tmp_path, encoding):
    text = "token ghp_" + "a" * 36
    (tmp_path / "data" / "config" / "out.txt").write_text(text, encoding=encoding)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "out.txt" in note
    assert git(repo, "branch", "--list", "laptop") == ""


@pytest.mark.parametrize("fresh", [False, True])
def test_a_new_disk_does_not_empty_the_uploaded_record(cfg, repo, tmp_path, fresh):
    assert backup.run(Machine(), cfg)[0]
    before = git(repo, "rev-parse", "laptop")
    shutil.rmtree(tmp_path / "backups")
    for path in (tmp_path / "data" / "secretary").iterdir():
        path.unlink()
    if fresh:
        WorkStore(cfg.work_file).add("新的", [["python", "-V"]], now=NOW)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "secretary/work-export.jsonl" in note
    assert git(repo, "rev-parse", "laptop") == before


def test_a_repo_further_up_is_not_used(cfg, repo, tmp_path):
    data = tmp_path / "data"
    (data / ".git").rename(tmp_path / ".git")
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "最上層" in note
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


def test_pinned_words_of_the_chat_are_not_uploaded_63(cfg, repo, tmp_path, monkeypatch):
    def files():
        return git(repo, "ls-tree", "-r", "--name-only", "laptop").split("\n")

    (tmp_path / "data" / "secretary" / "pins.json").write_text("[]", encoding="utf-8")
    with monkeypatch.context() as before:
        before.setattr(backup, "AT_HOME", ())
        assert backup.run(Machine(), cfg)[0]
    assert "secretary/pins.json" in files()
    assert backup.run(Machine(), cfg)[0]  # one that went up earlier leaves the branch
    assert "secretary/pins.json" not in files()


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
    cfg.backup_dir = str(tmp_path / "other-backups")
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
