"""Stop hook: Claude may not finish while its code changes are unchecked.

Exit 2 sends Claude back to work with the reason on stderr. Any other failure code
counts as a broken hook and lets Claude finish, so a failed check must be exit 2.

The hook runs only ``ruff``, which reads code without executing it. It does not run
pytest: hooks skip the permission rules and the sandbox, and pytest executes files the
agent can edit (docs/agent-permissions.md). Instead ``tests/conftest.py`` records which
version of the files a full green run covered, and the hook compares.

This is a reminder with teeth, not a guarantee: the record is a plain file, and after
MAX_TRIES the hook lets go so a session is never trapped. CI stays the real gate.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

MAX_TRIES = 3
PASSED_FILE = "ai-workbench-tests-passed"
# Names that may hold logins: name, size and time count, the file is never opened.
PRIVATE = re.compile(
    r"(^|/)(\.env[^/]*(/.*)?|[^/]*(auth|credential|secret|token)[^/]*\.json|[^/]*\.(pem|key)"
    r"|id_(rsa|dsa|ecdsa|ed25519)[^/]*|[^/.]*credentials|(secrets|\.ssh|\.openclaw|\.codex/auth)/.*)$",
    re.IGNORECASE,
)
STATE_FILE = "ai-workbench-stop-{}.json"


def _tool(name: str) -> str | None:
    """Full path of a program on PATH.

    Windows also looks in the current folder, which is the project, unless told not to.
    """
    os.environ["NODEFAULTCURRENTDIRECTORYINEXEPATH"] = "1"
    project = {
        os.path.normcase(os.path.normpath(folder))
        for folder in (os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    }
    folders = [
        folder
        for folder in os.environ.get("PATH", "").split(os.pathsep)
        if os.path.isabs(folder) and os.path.normcase(os.path.normpath(folder)) not in project
    ]
    found = shutil.which(name, path=os.pathsep.join(folders))
    return os.path.abspath(found) if found else None


def _git(root: Path, *args: str) -> str:
    git = _tool("git")
    if git is None:
        raise FileNotFoundError("git")
    done = subprocess.run(  # noqa: S603 - fixed program, no shell
        [git, *args],
        cwd=root,
        capture_output=True,
        encoding="utf-8",
        errors="surrogateescape",
        timeout=30,
        check=True,
    )
    return done.stdout


def _private_file(root: Path, name: str) -> Path:
    """Inside the git folder: never committed, and separate for each worktree."""
    return Path(_git(root, "rev-parse", "--absolute-git-dir").strip()) / name


def _base(root: Path) -> str:
    # Without origin/main this fails and the owner is told that nothing was checked:
    # comparing with HEAD instead would quietly skip everything already committed.
    return _git(root, "merge-base", "HEAD", "origin/main").strip()


def _is_code(name: str) -> bool:
    """Markdown is left out: a wording change should not cost a full test run."""
    return bool(name) and not name.lower().endswith(".md")


def _changes(root: Path, *versions: str) -> dict[str, str]:
    """Code files that differ, with git's status line: ":mode mode blob blob M"."""
    raw = _git(
        root, "diff", "--raw", "--no-abbrev", "--no-renames", "--relative", "-z", *versions
    ).split("\0")
    return {name: how for how, name in zip(raw[::2], raw[1::2], strict=False) if _is_code(name)}


def _look(root: Path) -> tuple[str, set[str], dict[str, str]]:
    """The commit on main to compare with, the files changed in the folder, and the changes
    that only git has: tests read the folder, so they cannot see those.

    Only git has a change when the index or the last commit differs from main while the
    folder still has main's version, or when git dropped a file that is still in the folder.
    A file that differs everywhere is left alone: staging in parts is normal, and the
    folder's version gets tested.
    """
    base = _base(root)
    folder = _changes(root, base)
    index, commit = _changes(root, "--cached", base), _changes(root, base, "HEAD")
    hidden = {name: how for name, how in commit.items() if name not in folder}
    for name, how in index.items():
        path = root / name  # a folder of that name is a change the tests do see
        dropped = how.endswith(" D") and (path.is_symlink() or path.is_file())
        if name not in folder or dropped:
            hidden[name] = hidden.get(name, "") + how
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0")
    return base, set(folder) | set(filter(_is_code, untracked)), hidden


def fingerprint(root: Path) -> str:
    """Identify the changes since main, in the folder or only in git; "" without any."""
    return _fingerprint(root, *_look(root))


def _fingerprint(root: Path, base: str, changed: set[str], hidden: dict[str, str]) -> str:
    names = sorted(changed)
    if not names and not hidden:
        return ""
    digest = hashlib.sha256(base.encode())
    for name, how in sorted(hidden.items()):
        digest.update(f"\0only in git {how} {name}".encode("utf-8", "surrogateescape"))
    for name in names:
        path = root / name
        digest.update(b"\0" + name.encode("utf-8", "surrogateescape") + b"\0")
        # a folder replaced by a link can lead outside the project
        inside = path.is_symlink() or path.resolve().is_relative_to(root.resolve())
        if PRIVATE.search(name) or not inside:
            info = path.lstat() if os.path.lexists(path) else None
            digest.update(repr(info and (info.st_size, info.st_mtime_ns)).encode())
        elif path.is_symlink():  # where it points, not what is there
            digest.update(b"link" + os.fsencode(path.readlink()))
        elif path.is_file():
            with path.open("rb") as file:
                digest.update(hashlib.file_digest(file, "sha256").digest())
        else:
            digest.update(b"not a file")
    return digest.hexdigest()


def record_tests_passed(root: Path, mark: str) -> None:
    _private_file(root, PASSED_FILE).write_text(mark, encoding="utf-8")


def tests_passed(root: Path, mark: str) -> bool:
    path = _private_file(root, PASSED_FILE)
    return path.is_file() and path.read_text(encoding="utf-8").strip() == mark


def lint_problems(root: Path) -> str:
    ruff = _tool("ruff")
    if ruff is None:
        return '找不到 ruff；先 `pip install -e ".[dev]"`，並用裝好它的環境啟動 Claude Code。'
    for args in (
        ["check", "--no-fix", "--no-fix-only", "--output-format", "concise", "."],
        ["format", "--check", "."],
    ):
        done = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [ruff, *args],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
        if done.returncode:
            return f"`ruff {' '.join(args)}` 沒過：\n{(done.stdout + done.stderr)[-4000:]}"
    return ""


def _load_state(path: Path) -> dict:
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def decide(root: Path, session: str, again: bool) -> tuple[int, str]:
    """(2, reason for Claude), (0, note for the owner) or (0, "")."""
    base, changed, hidden = _look(root)
    mark = _fingerprint(root, base, changed, hidden)
    if not mark:
        return 0, ""
    # one file per session, so sessions in the same folder cannot reset each other's count
    session_key = hashlib.sha256(session.encode()).hexdigest()[:16]
    state_path = _private_file(root, STATE_FILE.format(session_key))
    mine = _load_state(state_path)
    if mine.get("gave_up") == mark:
        return 0, ""  # the owner was told about exactly these files already
    problem = lint_problems(root)
    if not problem and hidden:
        problem = (
            "這些檔案在 git 裡（暫存區或 commit）和資料夾裡不一樣，`pytest` 只看得到資料夾："
            f"{'、'.join(sorted(hidden)[:10])}。是你改的，就讓兩邊一致再重跑 `pytest`；"
            "不是你改的不要動，直接告訴主人。"
        )
    if not problem and not tests_passed(root, mark):
        problem = "目前的程式還沒有一次完整、全綠的 `pytest`（不帶參數）；改過檔案就要重跑。"
    if not problem:
        state_path.unlink(missing_ok=True)
        return 0, ""
    tries = (mine.get("tries", 0) if again else 0) + 1
    gave_up = tries > MAX_TRIES
    state = {"gave_up": mark} if gave_up else {"tries": tries}
    state_path.write_text(json.dumps(state), encoding="utf-8")
    if gave_up:
        return 0, f"收工檢查試了 {MAX_TRIES} 次還沒過，先放行；這份程式不算完成。\n{problem}"
    return 2, (
        f"收工檢查（第 {tries}／{MAX_TRIES} 次）：{problem}\n"
        "修好再收工。不要為了通過而改測試的期望值；需要主人決定或沒辦法跑時，直接說明還沒驗證什麼。"
    )


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            # Windows consoles default to cp932 etc.; file names may hold any bytes on Linux.
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        event = json.load(sys.stdin)
        root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event["cwd"])
        again = event.get("stop_hook_active") is True
        code, text = decide(root, str(event.get("session_id")), again)
    except Exception as error:  # a broken check must not trap the session
        code, text = 0, f"收工檢查自己壞了（{type(error).__name__}），這次沒有檢查。"
    if code == 2:
        print(text, file=sys.stderr)
    elif text:
        print(json.dumps({"systemMessage": text}, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
