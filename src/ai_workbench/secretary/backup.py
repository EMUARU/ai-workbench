"""Once a day: a safe copy of the work record, on this computer only.

1. ``work_file`` is copied with SQLite's own backup call, so a copy taken during a write
   is still whole. The copy is checked, kept in ``backup_dir`` and dropped after
   ``backup_keep_days``. The newest copy is never dropped. A record that lost something an
   earlier backup has (deleted and started again, say) is refused, so it cannot replace it.
2. The copy is written out as JSON lines next to ``work_file`` and rebuilt from them once,
   to prove that the text alone is enough to restore the record.

One backup runs at a time. The last result is kept in ``state_dir/backup.json``.
The brief names a failure that is still there; one that a later try fixed is not news.
"""

from __future__ import annotations

import json
import re
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing, suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.doctor.system import System
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import locked
from ai_workbench.secretary.work import APP_ID, FORMAT, WorkStore

STALE_DAYS = 2
COPY_S = 60.0  # another program may hold the work record; the watcher must not hang on it
_NAME = re.compile(r"work-(\d{4}-\d{2}-\d{2})\.sqlite3")


class BackupError(RuntimeError):
    """Its text is shown to the owner."""


# --- the work record ---------------------------------------------------------


def _rows(path: Path) -> list[tuple[int, str]]:
    with closing(sqlite3.connect(path)) as conn:
        if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise BackupError("工作紀錄的備份檔檢查沒過")
        return conn.execute("SELECT seq, body FROM events ORDER BY seq").fetchall()


def _copy(source: Path, target: Path) -> None:
    end = time.monotonic() + COPY_S

    def progress(*_: object) -> None:  # called after every step, a refused one too
        if time.monotonic() > end:
            raise BackupError("工作紀錄一直被占用，沒有備份")

    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst, pages=500, progress=progress)


def copy_work(cfg: SecretaryConfig, today: date) -> Path | None:
    """A checked copy for today, or None when there is no work record yet."""
    source = Path(cfg.work_file)
    if source.resolve().is_relative_to(Path(cfg.backup_dir).resolve()):
        # e.g. an old copy put back into use: it would be replaced or dropped as a backup
        raise BackupError("work_file 指到備份資料夾裡；請先把它複製到別的資料夾再用")
    if not source.exists():
        return None
    WorkStore(source).snapshot()  # refuses a file that is not a work record
    folder = Path(cfg.backup_dir)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"work-{today.isoformat()}.sqlite3"
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    try:
        _copy(source, part)
        _continues(cfg, _rows(part))
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)
    return target


def _dated(cfg: SecretaryConfig) -> dict[date, Path]:
    found = {}
    try:
        paths = list(Path(cfg.backup_dir).iterdir())  # glob would hide a read error
    except FileNotFoundError:
        return {}
    except OSError as exc:
        raise BackupError(f"讀不了備份資料夾 {cfg.backup_dir}，這次沒有備份") from exc
    for path in paths:
        match = _NAME.fullmatch(path.name)
        if match:
            with suppress(ValueError):  # 2026-02-30 is somebody else's file
                found[date.fromisoformat(match[1])] = path
    return found


def _export_path(cfg: SecretaryConfig) -> Path:
    return Path(cfg.work_file).with_name("work-export.jsonl")


def _known(cfg: SecretaryConfig) -> Iterator[tuple[Path, list[tuple[int, str]]]]:
    """What earlier backups hold: every copy, and the export. One that cannot be read now
    (in use, damaged) stops the run: what it holds is unknown, so it is not passed over."""
    lines = _export_path(cfg)
    found = [(path, _rows) for _, path in sorted(_dated(cfg).items(), reverse=True)]
    if lines.exists():
        found.append((lines, _read))
    for path, read in found:
        try:
            rows = read(path)
        except (OSError, ValueError, sqlite3.Error, BackupError) as exc:
            raise BackupError(
                f"讀不了舊備份 {path}，這次沒有備份。可能有別的程式正開著它；"
                f"如果是壞了，就把它移到別的資料夾"
            ) from exc
        yield path, rows


def _continues(cfg: SecretaryConfig, rows: list[tuple[int, str]]) -> None:
    """The record only ever grows. One that does not start with everything in every earlier
    backup is a new or older file, and must not take the place of the last good copy."""
    for path, before in _known(cfg):
        if rows[: len(before)] != before:
            raise BackupError(
                f"工作紀錄少了備份裡已有的內容，沒有覆蓋備份。要找回就從 {path} 還原；"
                f"確定不要舊的，就把它移到別的資料夾"
            )


def drop_old(cfg: SecretaryConfig, today: date) -> None:
    found = _dated(cfg)
    limit = today - timedelta(days=cfg.backup_keep_days)
    for day in sorted(found)[:-1]:
        if day <= limit:
            found[day].unlink()


def export(copy: Path, target: Path) -> None:
    text = "".join(
        json.dumps({"seq": seq, "body": body}, ensure_ascii=False) + "\n"
        for seq, body in _rows(copy)
    )
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)  # a link left there would be written through
    part.write_text(text, encoding="utf-8", newline="\n")
    part.replace(target)


def _read(lines: Path) -> list[tuple[int, str]]:
    rows = []
    for r in (json.loads(x) for x in lines.read_text(encoding="utf-8").split("\n") if x):
        seq, body = (r.get("seq"), r.get("body")) if isinstance(r, dict) else (None, None)
        if type(seq) is not int or not -(2**63) <= seq < 2**63 or not isinstance(body, str):
            raise BackupError("匯出檔裡有看不懂的一筆")
        rows.append((seq, body))
    return rows


def restore(lines: Path, target: Path) -> int:
    """Build a new work record from an export. Never writes over an existing file."""
    if target.exists():
        raise BackupError(f"{target} 已經存在，不覆蓋；請換一個檔名")
    rows = _read(lines)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        new = Path(tmp) / "new.sqlite3"
        _build(new, rows)
        target.hardlink_to(new)  # unlike a rename, refuses an existing file everywhere
    return len(rows)


def _build(path: Path, rows: list[tuple[int, str]]) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(f"PRAGMA application_id={APP_ID}")
        conn.execute(f"PRAGMA user_version={FORMAT}")
        conn.execute(
            "CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT NOT NULL)"
        )
        conn.executemany("INSERT INTO events (seq, body) VALUES (?, ?)", rows)


def _prove(copy: Path, lines: Path) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        rebuilt = Path(tmp) / "work.sqlite3"
        restore(lines, rebuilt)
        if _rows(rebuilt) != _rows(copy):
            raise BackupError("工作紀錄匯出後還原不回來")


# --- once a day --------------------------------------------------------------


def _status(cfg: SecretaryConfig) -> Path:
    return Path(cfg.state_dir) / "backup.json"


def last(cfg: SecretaryConfig) -> dict:
    """The last run, or {} when there was none or the file cannot be read."""
    try:
        data = json.loads(_status(cfg).read_text(encoding="utf-8"))
        datetime.fromisoformat(data["at"])
        return data
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def due(cfg: SecretaryConfig, now: datetime) -> bool:
    """On, and not yet done today. A failed run is tried again on the next round."""
    if not cfg.backup_dir:
        return False
    seen, tz = last(cfg), ZoneInfo(cfg.timezone)
    if not seen or seen.get("ok") is not True:
        return True
    return datetime.fromisoformat(seen["at"]).astimezone(tz).date() != now.astimezone(tz).date()


def run(system: System, cfg: SecretaryConfig) -> tuple[bool, str]:
    if not cfg.backup_dir:
        return False, "備份沒開：secretary.toml 的 [paths] 要設 backup_dir"
    try:
        with locked(Path(cfg.state_dir) / "backup", 0.5):
            return _run(system, cfg)
    except TimeoutError:
        return False, "另一個備份正在跑，這次不做"


def _run(system: System, cfg: SecretaryConfig) -> tuple[bool, str]:
    now = system.now()
    today = now.astimezone(ZoneInfo(cfg.timezone)).date()
    notes: list[str] = []
    try:
        copy = copy_work(cfg, today)
        if copy is None and any(rows for _, rows in _known(cfg)):
            raise BackupError(f"工作紀錄不見了：{cfg.work_file}；舊的備份還在 {cfg.backup_dir}")
        if copy is None:
            notes.append("還沒有工作紀錄")
        else:
            lines = _export_path(cfg)
            export(copy, lines)
            _prove(copy, lines)
            drop_old(cfg, today)
            notes.append("工作紀錄已備份，也確認還原得回來")
        ok = True
    except BackupError as exc:
        ok, notes = False, [*notes, str(exc)]
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        ok, notes = False, [*notes, f"備份出錯（{type(exc).__name__}）"]
    note = "；".join(notes)
    path = _status(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"at": now.isoformat(), "ok": ok, "note": note}
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    part.replace(path)
    return ok, note
