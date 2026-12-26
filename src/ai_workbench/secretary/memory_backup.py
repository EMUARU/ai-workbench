"""The owner's memory, sealed, beside the work record's export (ADR 0031).

Each scope (general, private, …) becomes one text file ``memory/<scope>.sealed`` next to
``work_file``. The daily upload takes it to the private repo like the other files there.
Only the key opens it. The key stays on this computer, and the owner keeps a second copy
elsewhere: without that copy the backup is useless once this computer is gone.

A sealed file is three plain lines (format, scope, key id) and base64 of nonce (12 bytes),
tag (16) and AES-256-GCM ciphertext; the three lines are authenticated too. Inside is JSON
with every file of the scope.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path

from ai_workbench.secretary.config import SecretaryConfig

FORMAT = "ai-workbench memory 1"
LOG = "facts-log.jsonl"  # beside the facts; it lets the owner undo
_SCOPE = re.compile(r"[a-z][a-z0-9-]{0,30}")
_SEAL = Path(__file__).with_name("seal.mjs")
_KEY_NOTE = """\
這是記憶備份的鑰匙。請把下面那一行存進你的密碼管理器。
這台電腦壞掉或不見時，要有它才打得開備份。不要傳給別人，也不要貼進對話。

"""


class MemoryBackupError(RuntimeError):
    """Its text is shown to the owner. It never holds memory or the key."""


class OtherKeyError(MemoryBackupError):
    pass


# --- the key -----------------------------------------------------------------


class NoNodeError(MemoryBackupError):
    """Node did not run, so nothing is known about the backup: it is not damaged."""


def _text(raw: bytes) -> str:
    """32 bytes and a check, in letters and digits that survive copying by hand."""
    body = base64.b32encode(raw + hashlib.sha256(raw).digest()[:3]).decode()
    return "AIWB-" + "-".join(body[i : i + 7] for i in range(0, len(body), 7))


def read_key(text: str) -> bytes:
    found = re.search(r"AIWB[-\s]*((?:[A-Z2-7][-\s]*){56})(?![A-Z2-7])", text.upper())
    raw = base64.b32decode(re.sub(r"[-\s]", "", found[1])) if found else b""
    if len(raw) != 35 or hashlib.sha256(raw[:32]).digest()[:3] != raw[32:]:
        raise MemoryBackupError("鑰匙不對，可能少了或打錯了字")
    return raw[:32]


def key_id(key: bytes) -> str:
    return hashlib.sha256(b"id" + key).hexdigest()[:8]


def _key_file(cfg: SecretaryConfig) -> Path:
    if not cfg.memory_key:
        raise MemoryBackupError("還沒設 [paths] memory_key（放鑰匙的檔案）")
    path = Path(cfg.memory_key).expanduser().absolute()
    for name in (cfg.data_repo, cfg.backup_dir):
        if name and path.resolve().is_relative_to(Path(name).resolve()):
            raise MemoryBackupError("鑰匙不能和備份放在一起，請換一個資料夾")
    return path


def new_key(cfg: SecretaryConfig) -> Path:
    """Makes the key once. An existing one is never replaced: old backups need it."""
    path = _key_file(cfg)
    if any(_folder(cfg).glob("*.sealed")):
        raise MemoryBackupError("已經有備份了，要用原來的鑰匙；從密碼管理器放回那個檔案")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise MemoryBackupError("鑰匙已經有了，不會換掉") from None
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(_KEY_NOTE + _text(secrets.token_bytes(32)) + "\n")
    return path


def load_key(cfg: SecretaryConfig) -> bytes:
    try:
        raw = _key_file(cfg).read_bytes()
    except FileNotFoundError:
        raise MemoryBackupError("找不到記憶備份的鑰匙，沒有備份記憶") from None
    # On a new computer the owner makes this file by hand; Windows may save it as UTF-16.
    wide = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    return read_key(raw.decode("utf-16" if wide else "utf-8", errors="ignore"))


def show_key(cfg: SecretaryConfig) -> bool:
    """Opens the key in Notepad. Its text is never printed: that can end up in a chat."""
    path = _key_file(cfg)
    load_key(cfg)
    notepad = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32" / "notepad.exe"
    if not notepad.is_file():
        return False
    subprocess.Popen([str(notepad), str(path)])  # noqa: S603
    return True


def _confirmed(cfg: SecretaryConfig) -> Path:
    return Path(cfg.state_dir) / "memory-key-checked.txt"


def check_key(cfg: SecretaryConfig, typed: str) -> bool:
    """The copy in the password manager is the same key; that is remembered."""
    key = load_key(cfg)
    if read_key(typed) != key:
        return False
    _confirmed(cfg).parent.mkdir(parents=True, exist_ok=True)
    _confirmed(cfg).write_text(key_id(key), encoding="utf-8")
    return True


def second_key_missing(cfg: SecretaryConfig) -> bool:
    if not cfg.memory_files:
        return False
    try:
        return _confirmed(cfg).read_text(encoding="utf-8") != key_id(load_key(cfg))
    except (OSError, ValueError, MemoryBackupError):
        return True


# --- sealing -----------------------------------------------------------------


def _node(node: str, action: str, key: bytes, head: str, data: bytes) -> bytes:
    ask = {"action": action, "key": key.hex(), "head": head}
    ask["data"] = base64.b64encode(data).decode()
    try:
        done = subprocess.run(  # noqa: S603
            [node, str(_SEAL)],
            input=json.dumps(ask).encode(),
            capture_output=True,
            timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (OSError, subprocess.TimeoutExpired):
        raise NoNodeError(f"跑不了 Node（[paths] node = {node}）") from None
    if done.returncode:  # Node's own message can hold parts of the request
        raise MemoryBackupError("加密失敗" if action == "seal" else "打不開：鑰匙不對，或檔案壞了")
    return base64.b64decode(done.stdout)


def seal(node: str, key: bytes, scope: str, files: dict[str, str]) -> str:
    head = f"{FORMAT}\n{scope}\nkey {key_id(key)}\n"
    inside = json.dumps({"files": files}, ensure_ascii=False).encode()
    body = base64.b64encode(_node(node, "seal", key, head, inside)).decode()
    return head + "\n".join(body[i : i + 76] for i in range(0, len(body), 76)) + "\n"


def unseal(node: str, key: bytes, text: str) -> tuple[str, dict[str, str]]:
    lines = text.replace("\r\n", "\n").split("\n")
    if lines[0] != FORMAT or len(lines) < 4:
        raise MemoryBackupError("這不是記憶的備份檔，或是比較新的格式")
    if lines[2] != f"key {key_id(key)}":
        raise OtherKeyError("這份備份要用另一把鑰匙")
    try:
        body = base64.b64decode("".join(lines[3:]), validate=True)
    except binascii.Error:
        raise MemoryBackupError("備份檔壞了") from None
    inside = json.loads(_node(node, "open", key, "\n".join(lines[:3]) + "\n", body))
    return lines[1], inside["files"]


# --- every day ---------------------------------------------------------------


def _folder(cfg: SecretaryConfig) -> Path:
    return Path(cfg.work_file).with_name("memory")


def _scopes(cfg: SecretaryConfig) -> dict[str, Path]:
    if not isinstance(cfg.memory_files, dict):
        raise MemoryBackupError("[backup] memory_files 要寫成 { general = '檔案' }")
    out = {}
    for scope, name in cfg.memory_files.items():
        path = Path(str(name)).expanduser()
        if not _SCOPE.fullmatch(scope) or not path.is_absolute():
            raise MemoryBackupError(f"memory_files 的 {scope} 要寫完整路徑，名稱用小寫英文")
        out[scope] = path
    return out


def _read(facts: Path) -> dict[str, str]:
    if not facts.is_file():
        return {}
    files = {facts.name: facts.read_bytes().decode("utf-8")}
    log = facts.with_name(LOG)
    if log.is_file():
        files[LOG] = log.read_bytes().decode("utf-8")
    return files


def _held(node: str, key: bytes, target: Path) -> tuple[str, dict[str, str]] | None:
    """What the last backup holds; None when there is none, or it is damaged."""
    if not target.exists():
        return None
    try:
        return unseal(node, key, target.read_text(encoding="utf-8"))
    except (OtherKeyError, NoNodeError):
        raise  # sealing with a new key would hide that the old one is gone
    except (MemoryBackupError, ValueError):
        return None


def _continues(before: dict[str, str], now: dict[str, str]) -> bool:
    """The log only ever grows. One that does not start with the old one belongs to a memory
    that was lost and begun again. (Facts deleted by hand leave the log whole: that is fine.)"""
    return now.get(LOG, "").startswith(before.get(LOG, ""))


def may_replace(cfg: SecretaryConfig, before: str, after: str) -> bool:
    """Whether an uploaded backup may give way to this one: same key, nothing lost."""
    if before == after:
        return True
    try:
        key = load_key(cfg)
        scope, now = unseal(cfg.node, key, after)
    except MemoryBackupError:
        return False
    try:
        then = unseal(cfg.node, key, before)
    except (OtherKeyError, NoNodeError):
        return False
    except (MemoryBackupError, ValueError):
        return True  # damaged: nothing to keep
    return then[0] == scope and _continues(then[1], now)


def _put(target: Path, text: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    part.write_text(text, encoding="utf-8", newline="\n")
    part.replace(target)


def _one(cfg: SecretaryConfig, key: bytes, scope: str, facts: Path, replace: bool) -> Path | None:
    target = _folder(cfg) / f"{scope}.sealed"
    try:
        now = _read(facts)
    except UnicodeDecodeError:
        raise MemoryBackupError(f"{scope} 的記憶檔不是文字，沒有備份") from None
    if not now.get(facts.name, "").strip():
        if target.exists():  # lost, not forgotten: the plugin always leaves its heading
            raise MemoryBackupError(f"{scope} 的記憶不見了，舊的備份留著，可以還原")
        return None
    before = _held(cfg.node, key, target)
    if before == (scope, now):
        return target
    if before and not replace and not _continues(before[1], now):
        raise MemoryBackupError(
            f"{scope} 的記憶少了備份裡已有的內容，舊的備份留著，可以還原；"
            f"確定不要舊的，就跑 secretary backup --replace-memory"
        )
    text = seal(cfg.node, key, scope, now)
    if unseal(cfg.node, key, text) != (scope, now):
        raise MemoryBackupError(f"{scope} 的備份打開後不一樣，沒有存")
    _put(target, text)
    return target


def backup(cfg: SecretaryConfig, replace: bool = False) -> tuple[list[Path], list[str], list[str]]:
    """Seals each scope that changed, and opens what it wrote.

    Returns the files to upload, notes and problems. A scope with a problem does not keep
    the others from their backup."""
    kept, waiting, notes, problems = [], [], [], []
    try:
        scopes = _scopes(cfg)
        key = load_key(cfg) if scopes else b""
    except MemoryBackupError as exc:
        return [], [], [str(exc)]
    for scope, facts in scopes.items():
        try:
            done = _one(cfg, key, scope, facts, replace)
            kept.append(done) if done else waiting.append(scope)
        except MemoryBackupError as exc:
            problems.append(str(exc))
        except (OSError, ValueError) as exc:
            problems.append(f"{scope} 的記憶備份出錯（{type(exc).__name__}）")
    if kept:
        notes.append(f"記憶已加密備份（{'、'.join(p.stem for p in kept)}）")
    if waiting:
        notes.append(f"{'、'.join(waiting)} 還沒有記憶")
    if kept and second_key_missing(cfg):
        notes.append("第二把鑰匙還沒確認，筆電壞了會打不開")
    return kept, notes, problems


def _aside(cfg: SecretaryConfig, target: Path) -> Path:
    """Moves a sealed file out of the way, to a name that is not taken."""
    number, there = 1, Path(cfg.state_dir)
    there.mkdir(parents=True, exist_ok=True)
    while (kept := there / f"memory-{target.stem}-{number}.sealed").exists():
        number += 1
    return Path(shutil.move(target, kept))


def restore(cfg: SecretaryConfig, sealed: Path, folder: Path) -> tuple[list[Path], Path | None]:
    """Writes the files of one scope into `folder`. Never over an existing file.

    Restored to where the memory lives, it is also what the next backup goes on from: one made
    here in between, of a memory begun again, would refuse it as too small. That one is moved
    aside, not lost: it can also hold more than the restored one. (files, the one moved)"""
    whole = sealed.read_text(encoding="utf-8")
    scope, files = unseal(cfg.node, load_key(cfg), whole)
    home = _scopes(cfg).get(scope)
    targets = {folder / name: text for name, text in files.items()}
    if any(Path(name).name != name or name in ("", ".", "..") for name in files):
        raise MemoryBackupError("備份裡的檔名不對")
    if there := [t.name for t in targets if t.exists()]:
        raise MemoryBackupError(f"{'、'.join(there)} 已經存在，不覆蓋；請換一個資料夾")
    folder.mkdir(parents=True, exist_ok=True)
    for target, text in targets.items():
        with target.open("xb") as fh:
            fh.write(text.encode("utf-8"))
    kept, target = None, _folder(cfg) / f"{scope}.sealed"
    if home and home.parent.resolve() == folder.resolve():
        if target.exists() and target.read_bytes() != whole.encode("utf-8"):
            kept = _aside(cfg, target)
        _put(target, whole)
    return list(targets), kept
