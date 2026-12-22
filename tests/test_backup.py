"""The daily copy can be restored, and a missing or broken one is not called a success (#58)."""

from __future__ import annotations

import json
import shutil
import sqlite3
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_workbench.doctor.system import RealSystem
from ai_workbench.secretary import backup, cli, sources
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.prep import locked
from ai_workbench.secretary.work import WorkStore

NOW = datetime(2026, 12, 22, 4, 0, tzinfo=UTC)


class Machine(RealSystem):
    """Our clock, and no other program: a backup stays on this computer."""

    def now(self):
        return NOW

    def run(self, cmd, timeout_s, cwd=None):
        raise AssertionError(cmd)


@pytest.fixture
def cfg(tmp_path):
    cfg = SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        backup_dir=str(tmp_path / "backups"),
        work_file=str(tmp_path / "data" / "secretary" / "work.sqlite3"),
        quota_ledger=str(tmp_path / "data" / "ledger" / "quota-daily.csv"),
    )
    WorkStore(cfg.work_file).add("寫報告 — 第一版", [["python", "-V"]], now=NOW)
    return cfg


def test_the_copy_and_the_text_both_give_the_record_back(cfg, tmp_path):
    system = Machine()
    ok, note = backup.run(system, cfg)
    assert ok, note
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
        shutil.copyfile(cfg.work_file, folder / name)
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
    Path(cfg.work_file).unlink()
    assert backup.run(system, cfg)[0] is False
    assert backup.due(cfg, NOW)


def test_trouble_is_named_in_the_brief(cfg, tmp_path):
    system = Machine()
    assert "還沒有備份" in sources.backups(system, cfg, NOW)[0].title
    assert sources.backups(system, replace(cfg, backup_dir=""), NOW) == []
    backup.run(system, cfg)
    assert sources.backups(system, cfg, NOW) == []
    late = sources.backups(system, cfg, NOW + timedelta(days=3))
    assert "沒有備份" in late[0].title
    Path(cfg.work_file).unlink()
    backup.run(system, cfg)
    assert "每日備份失敗" in sources.backups(system, cfg, NOW)[0].title
    backup.restore(tmp_path / "data" / "secretary" / "work-export.jsonl", Path(cfg.work_file))
    backup.run(system, cfg)
    assert sources.backups(system, cfg, NOW) == []  # it works again: nothing to do


def test_a_work_record_that_disappeared_is_a_failure(cfg, tmp_path):
    assert backup.run(Machine(), cfg)[0]
    for path in (tmp_path / "data" / "secretary").iterdir():
        path.unlink()
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "不見了" in note
    assert (tmp_path / "backups" / "work-2026-12-22.sqlite3").exists()


def test_a_leftover_link_is_not_written_through(cfg, tmp_path):
    other = tmp_path / "other.txt"
    other.write_text("keep", encoding="utf-8")
    (tmp_path / "state").mkdir()
    (tmp_path / "backups").mkdir()
    for part in ("data/secretary/work-export.jsonl", "state/backup.json",
                 "backups/work-2026-12-22.sqlite3"):  # fmt: skip
        (tmp_path / f"{part}.part").hardlink_to(other)
    ok, note = backup.run(Machine(), cfg)
    assert ok, note
    assert other.read_text(encoding="utf-8") == "keep"


@pytest.mark.parametrize("export_lost", [False, True])
def test_a_record_started_again_does_not_replace_the_good_copy(cfg, tmp_path, export_lost):
    want = WorkStore(cfg.work_file).all()
    copy = tmp_path / "backups" / "work-2026-12-22.sqlite3"
    lines = tmp_path / "data" / "secretary" / "work-export.jsonl"
    assert backup.run(Machine(), cfg)[0]
    Path(cfg.work_file).unlink()
    if export_lost:
        lines.unlink()
    WorkStore(cfg.work_file).add("新的", [["python", "-V"]], now=NOW)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "沒有覆蓋備份" in note and str(copy) in note
    assert WorkStore(copy).all() == want
    if not export_lost:
        backup.restore(lines, tmp_path / "back.sqlite3")
        assert WorkStore(tmp_path / "back.sqlite3").all() == want
        lines.rename(tmp_path / "old.jsonl")
    copy.rename(tmp_path / "old.sqlite3")  # the owner lets the old one go
    assert backup.run(Machine(), cfg)[0]


def test_an_earlier_copy_that_cannot_be_read_is_not_passed_over(cfg, tmp_path):
    """The live folder is lost, and the last copy is open in another program."""
    copy = tmp_path / "backups" / "work-2026-12-21.sqlite3"
    copy.parent.mkdir()
    shutil.copyfile(cfg.work_file, copy)
    Path(cfg.work_file).unlink()
    WorkStore(cfg.work_file).add("新的", [["python", "-V"]], now=NOW)
    conn = sqlite3.connect(copy, isolation_level=None)
    conn.execute("BEGIN EXCLUSIVE")
    try:
        ok, note = backup.run(Machine(), cfg)
    finally:
        conn.close()
    assert not ok and "讀不了舊備份" in note
    assert "沒有覆蓋備份" in backup.run(Machine(), cfg)[1]
    copy.write_text("damaged", encoding="utf-8")
    assert "讀不了舊備份" in backup.run(Machine(), cfg)[1]
    assert [p.name for p in copy.parent.iterdir()] == [copy.name]


def test_every_earlier_copy_counts_not_only_the_latest_date(cfg, tmp_path):
    """The clock was a day ahead once, so the later date holds the older record."""
    folder, lines = tmp_path / "backups", tmp_path / "data" / "secretary" / "work-export.jsonl"
    folder.mkdir()
    shutil.copyfile(cfg.work_file, folder / "work-2026-12-23.sqlite3")
    WorkStore(cfg.work_file).add("第二件", [["python", "-V"]], now=NOW)
    assert backup.run(Machine(), cfg)[0]
    want = WorkStore(cfg.work_file).all()
    shutil.copyfile(folder / "work-2026-12-23.sqlite3", cfg.work_file)
    lines.unlink()
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "work-2026-12-22" in note
    assert WorkStore(folder / "work-2026-12-22.sqlite3").all() == want


def test_a_backup_folder_that_cannot_be_listed_stops_the_run(cfg, tmp_path, monkeypatch):
    copy = tmp_path / "backups" / "work-2026-12-22.sqlite3"
    assert backup.run(Machine(), cfg)[0]
    before = copy.read_bytes()
    WorkStore(cfg.work_file).add("第二件", [["python", "-V"]], now=NOW)

    def broken(self):
        raise OSError("I/O error")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "iterdir", broken)
        ok, note = backup.run(Machine(), cfg)
    assert not ok and "讀不了備份資料夾" in note
    assert copy.read_bytes() == before


def test_a_record_that_grew_is_backed_up_over_the_same_day(cfg, tmp_path):
    assert backup.run(Machine(), cfg)[0]
    WorkStore(cfg.work_file).add("第二件", [["python", "-V"]], now=NOW)
    assert backup.run(Machine(), cfg)[0]
    copy = tmp_path / "backups" / "work-2026-12-22.sqlite3"
    assert WorkStore(copy).all() == WorkStore(cfg.work_file).all()


def test_an_old_copy_in_use_as_the_live_record_is_never_dropped(cfg, tmp_path):
    assert backup.run(Machine(), cfg)[0]
    live = tmp_path / "backups" / "work-2026-12-01.sqlite3"
    (tmp_path / "backups" / "work-2026-12-22.sqlite3").rename(live)
    cfg.work_file = str(live)
    ok, note = backup.run(Machine(), cfg)
    assert not ok and "備份資料夾裡" in note
    assert [p.name for p in (tmp_path / "backups").iterdir()] == [live.name]


def test_no_work_record_yet_is_fine(cfg, tmp_path):
    cfg.work_file = str(tmp_path / "data" / "ledger" / "none.sqlite3")
    ok, note = backup.run(Machine(), cfg)
    assert ok and "還沒有工作紀錄" in note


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
    assert SecretaryConfig().backup_dir == ""  # off
    path.write_text(
        "[paths]\nbackup_dir = 'b'\n[backup]\nbackup_keep_days = 3\n",
        encoding="utf-8",
    )
    cfg = load_config(path)
    assert cfg.backup_dir == str(tmp_path / "b")
    assert cfg.backup_keep_days == 3
