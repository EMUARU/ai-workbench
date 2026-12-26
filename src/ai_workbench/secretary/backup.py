"""Once a day: a safe copy of the work record, and (if switched on) an off-laptop copy.

1. ``work_file`` is copied with SQLite's own backup call, so a copy taken during a write
   is still whole. The copy is checked, kept in ``backup_dir`` and dropped after
   ``backup_keep_days``. The newest copy is never dropped. A record that lost something an
   earlier backup has (deleted and started again, say) is refused, so it cannot replace it.
2. The copy is written out as JSON lines next to ``work_file`` and rebuilt from them once,
   to prove that the text alone is enough to restore the record.
3. With ``backup_push = true``, the settings, ledgers, incidents and secretary folders of
   ``data_repo`` go to one branch of the same private repo, never to main and never
   forced. This happens in a new temporary clone, so the live folder is not touched. A
   repo that is not private, a link, or text that looks like a sign-in stops it.

The owner's memory is sealed first and goes along (memory_backup.py). When that fails the
rest is still done, and the run counts as failed.

One backup runs at a time. The last result is kept in ``state_dir/backup.json``.
The brief names a failure that is still there; one that a later try fixed is not news.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import tempfile
import time
from collections.abc import Iterator
from contextlib import closing, suppress
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.doctor.system import System
from ai_workbench.secretary import memory_backup
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import locked
from ai_workbench.secretary.work import APP_ID, FORMAT, WorkStore

HELPERS = (".part", ".tmp", ".lock")  # left by a program that is writing, not a record
# Words of the chat, and the hash of a PIN, are not uploaded without encryption.
AT_HOME = ("pins.json", "private-lock.json")
FOLDERS = ("config", "ledger", "incidents", "secretary")
BRANCH = "laptop"
_EXPORT = "work-export.jsonl"
STALE_DAYS = 2
COPY_S = 60.0  # another program may hold the work record; the watcher must not hang on it
_NAME = re.compile(r"work-(\d{4}-\d{2}-\d{2})\.sqlite3")
_SIGN_IN = re.compile(
    r"\bsk-[\w-]{16,}|\bgh[pousr]_\w{20,}|\bgithub_pat_\w{20,}|\bxox[abprs]-[\w-]{10,}"
    r"|\bAIza[\w-]{30,}|\bAKIA[0-9A-Z]{16}|\beyJ[\w-]{20,}\.[\w-]+|-----BEGIN [A-Z ]*PRIVATE"
    r"|ntfy_token[\"'\\]*\s*[=:]\s*\\*[\"'][^\"'\\]"  # also inside the export's JSON strings
)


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
    return Path(cfg.work_file).with_name(_EXPORT)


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


# --- the private repo --------------------------------------------------------


def _no_links(folder: Path) -> None:
    """A link could bring in files from outside the four folders."""
    if folder.is_symlink() or folder.is_junction():
        raise BackupError(f"{folder.name} 是連結，不是真的檔案或資料夾，沒有上傳")
    if folder.is_dir():
        for path in folder.iterdir():
            _no_links(path)


def _no_sign_in(path: Path) -> None:
    """Looks at the text itself: Windows tools often write UTF-16, which a diff hides."""
    data = path.read_bytes()
    try:
        text = data.decode("utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise BackupError(f"{path.name} 不是看得懂的文字檔，檢查不了，沒有上傳")
    if _SIGN_IN.search(text):
        raise BackupError(f"{path.name} 裡有像登入資料的文字，沒有上傳")


def _keeps_uploaded(new: Path, rows: list[tuple[int, str]]) -> None:
    """The upload may be the only copy left, after a new disk for example."""
    for path in sorted(new.rglob(_EXPORT)):
        before = _read(path)
        if rows[: len(before)] != before:
            raise BackupError(
                f"工作紀錄少了私有 repo 的 {BRANCH} 分支已有的內容，沒有上傳。"
                f"要找回就從那裡的 {path.relative_to(new).as_posix()} 還原"
            )


def _keep_memory(
    cfg: SecretaryConfig, new: Path, repo: Path, sealed: list[Path], replace: bool
) -> dict[str, str]:
    """Uploaded memory that what is here must not replace: it is missing here (a new
    computer), sealed with another key, or holds more. {path in the repo: text}

    `replace` is the owner's word that what is here is right. It counts only for a
    memory sealed in this run (`sealed`), or a scope that is no longer in the settings."""
    fresh = {path.resolve() for path in sealed}

    def dropped(scope: str) -> bool:  # settings that are wrong say nothing about a scope
        return isinstance(cfg.memory_files, dict) and scope not in cfg.memory_files

    keep = {}
    for path in sorted(p for name in FOLDERS for p in (new / name).rglob("*.sealed")):
        name, before = path.relative_to(new).as_posix(), path.read_text(encoding="utf-8")
        here = Path(cfg.work_file).with_name("memory").resolve() / path.name
        inside = here.is_file() and any(here.is_relative_to(repo / name) for name in FOLDERS)
        after = here.read_text(encoding="utf-8") if inside else ""
        if replace and (here in fresh or dropped(path.stem)):
            continue
        if not after or not memory_backup.may_replace(cfg, before, after):
            keep[name] = before
    return keep


def _push(
    system: System,
    cfg: SecretaryConfig,
    lines: Path | None,
    sealed: list[Path],
    replace_memory: bool = False,
) -> tuple[str, str]:
    """(what was done, a problem with the memory that is left)"""
    repo = Path(cfg.data_repo).resolve()

    def git(at: Path, *args: str, ok: tuple[int, ...] = (0,)):
        res = system.run(["git", "-c", "credential.interactive=false", "-C", str(at), *args], 180)
        if res.rc not in ok:
            # the step only: git's own message can hold an address with a sign-in
            raise BackupError(f"git {args[0]} 失敗（{res.rc}）")
        return res

    top = git(repo, "rev-parse", "--show-toplevel").out.strip()
    if not top or not repo.samefile(top):  # git would quietly use a repo further up
        raise BackupError("data_repo 不是一個 git repo 的最上層資料夾，沒有上傳")
    inside = ""
    if lines:
        with suppress(ValueError):
            inside = lines.resolve().relative_to(repo).as_posix()
        if inside.split("/")[0] not in FOLDERS:
            raise BackupError("work_file 不在 data_repo 會上傳的資料夾裡，沒有上傳")
    if any(not path.resolve().is_relative_to(repo) for path in sealed):
        raise BackupError("work_file 不在 data_repo 裡，記憶的備份沒有上傳")
    plain = cfg.memory_files.values() if isinstance(cfg.memory_files, dict) else ()
    if any(Path(str(f)).expanduser().resolve().is_relative_to(repo) for f in plain):
        raise BackupError("記憶的原文放在 data_repo 裡，會沒加密就上傳；請移出去，這次沒有上傳")
    url = git(repo, "remote", "get-url", "origin").out.strip()
    seen = system.run([cfg.gh, "repo", "view", url, "--json", "isPrivate"], 60)
    try:
        private = seen.rc == 0 and json.loads(seen.out)["isPrivate"] is True
    except (ValueError, KeyError, TypeError):
        private = False
    if not private:
        raise BackupError("確認不了資料 repo 是私有的，沒有上傳")

    # A new clone every time, of the address just checked: nothing left over from an
    # earlier run can send it elsewhere, and no live folder is ever checked out over.
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        new = Path(tmp) / "data"
        known = git(repo, "ls-remote", "--exit-code", "--heads", url, BRANCH, ok=(0, 2))
        start = BRANCH if known.rc == 0 else "main"
        git(repo, "clone", "--quiet", "--depth=1", "--no-tags", f"--branch={start}", url, str(new))
        # The owner's own git settings can send a push to another address (pushInsteadOf).
        if git(new, "remote", "get-url", "--push", "--all", "origin").out.split() != [url]:
            raise BackupError("git 設定會把上傳送到別的位址，沒有上傳")
        for key in ("user.name", "user.email"):
            git(new, "config", key, git(repo, "config", key).out.strip())
        present = [name for name in FOLDERS if (repo / name).is_dir()]
        if not present:  # git would read an empty list as "everything"
            raise BackupError("data_repo 裡沒有要上傳的資料夾")
        for name in present:
            _no_links(repo / name)
        if start == BRANCH:
            _keeps_uploaded(new, _read(lines) if lines else [])
        keep = _keep_memory(cfg, new, repo, sealed, replace_memory) if start == BRANCH else {}
        for name in FOLDERS:  # also one that is gone from the live repo
            if (new / name).exists():
                shutil.rmtree(new / name)
        # The live repo picks the files: its ignore rules may be local or not committed.
        listed = git(
            repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *present
        ).out
        for name in sorted(set(listed.split("\0")) - {""}):
            source, target = repo / name, new / name
            if source.name in AT_HOME:
                continue
            if source.is_file() and ".sqlite3" not in source.name and source.suffix not in HELPERS:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
                _no_sign_in(target)
        for name, text in keep.items():
            (new / name).parent.mkdir(parents=True, exist_ok=True)
            (new / name).write_text(text, encoding="utf-8", newline="\n")
        # --force: the new clone now holds only what the live repo picked, so its own
        # (committed) ignore rules must not drop any of it.
        git(new, "add", "--all", "--force", "--", ".")
        if lines:
            staged = git(new, "show", f":{inside}", ok=(0, 128))
            if staged.rc or staged.out != lines.read_text(encoding="utf-8"):
                raise BackupError("工作紀錄沒有排進要上傳的內容（.gitignore 擋掉？），沒有上傳")
        for path in sealed:
            name = path.resolve().relative_to(repo).as_posix()
            if name in keep:
                continue
            staged = git(new, "show", f":{name}", ok=(0, 128))
            if staged.rc or staged.out != path.read_text(encoding="utf-8"):
                raise BackupError("記憶的備份沒有排進要上傳的內容（.gitignore 擋掉？），沒有上傳")
        left = ""
        if keep:
            left = (
                f"私有 repo 裡的記憶（{'、'.join(Path(n).stem for n in keep)}）比這裡完整，"
                f"或用另一把鑰匙，沒有蓋掉；先還原它（docs/secretary.md）。"
                f"確定不要舊的，就跑 secretary backup --replace-memory"
            )
        same = git(new, "diff", "--cached", "--quiet", ok=(0, 1)).rc == 0
        if same and start == BRANCH:
            return "沒有新的資料要上傳", left
        if not same:
            git(new, "commit", "--quiet", "-m", "chore(backup): daily copy from the laptop")
        git(new, "push", "--quiet", "origin", f"HEAD:refs/heads/{BRANCH}")
    return "已上傳到私有 repo", left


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
        # Lost memory needs a person: once an hour, not a new clone every few minutes.
        wait = timedelta(hours=1 if seen.get("rest_ok") else 0)
        return not seen or now - datetime.fromisoformat(seen["at"]) >= wait
    return datetime.fromisoformat(seen["at"]).astimezone(tz).date() != now.astimezone(tz).date()


def run(system: System, cfg: SecretaryConfig, replace_memory: bool = False) -> tuple[bool, str]:
    if not cfg.backup_dir:
        return False, "備份沒開：secretary.toml 的 [paths] 要設 backup_dir"
    try:
        with locked(Path(cfg.state_dir) / "backup", 0.5):
            return _run(system, cfg, replace_memory)
    except TimeoutError:
        return False, "另一個備份正在跑，這次不做"


def _run(system: System, cfg: SecretaryConfig, replace_memory: bool) -> tuple[bool, str]:
    now = system.now()
    today = now.astimezone(ZoneInfo(cfg.timezone)).date()
    notes: list[str] = []
    lines, problems = None, []
    try:
        # A problem with the memory does not stop the rest, but the run counts as failed.
        sealed, said, problems = memory_backup.backup(cfg, replace_memory)
        notes += said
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
        if cfg.backup_push:
            if not cfg.data_repo:
                raise BackupError("要上傳就要設 [paths] data_repo")
            done, left = _push(system, cfg, lines, sealed, replace_memory)
            notes.append(done)
            problems += [left] if left else []
        ok = not problems
        rest_ok = True
    except BackupError as exc:
        ok, rest_ok, notes = False, False, [*notes, str(exc)]
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as exc:
        ok, rest_ok, notes = False, False, [*notes, f"備份出錯（{type(exc).__name__}）"]
    note = "；".join([*notes, *problems])
    path = _status(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"at": now.isoformat(), "ok": ok, "note": note, "rest_ok": rest_ok}
    part = path.with_name(path.name + ".part")
    part.unlink(missing_ok=True)
    part.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    part.replace(path)
    return ok, note
