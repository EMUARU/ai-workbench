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
import shutil
import subprocess
import sys
from pathlib import Path

MAX_TRIES = 3
KEEP_SESSIONS = 20
PASSED_FILE = "ai-workbench-tests-passed"
STATE_FILE = "ai-workbench-stop-state.json"


def _git(root: Path, *args: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed program, no shell
        ["git", *args],  # noqa: S607 - git from PATH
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


def fingerprint(root: Path) -> str:
    """Identify the changes since main, committed or not; "" when there are none.

    Markdown is left out: a wording change should not cost a full test run.
    """
    try:
        base = _git(root, "merge-base", "HEAD", "origin/main").strip()
    except subprocess.CalledProcessError:  # no origin/main here
        base = _git(root, "rev-parse", "HEAD").strip()
    listed = _git(root, "diff", "--name-only", "--no-renames", "--relative", "-z", base)
    listed += _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    names = sorted({n for n in listed.split("\0") if n and not n.lower().endswith(".md")})
    if not names:
        return ""
    digest = hashlib.sha256(base.encode())
    for name in names:
        path = root / name
        digest.update(b"\0" + name.encode("utf-8", "surrogateescape") + b"\0")
        digest.update(
            hashlib.sha256(path.read_bytes()).digest() if path.is_file() else b"not a file"
        )
    return digest.hexdigest()


def record_tests_passed(root: Path, mark: str) -> None:
    _private_file(root, PASSED_FILE).write_text(mark, encoding="utf-8")


def tests_passed(root: Path, mark: str) -> bool:
    path = _private_file(root, PASSED_FILE)
    return path.is_file() and path.read_text(encoding="utf-8").strip() == mark


def lint_problems(root: Path) -> str:
    ruff = shutil.which("ruff")
    if ruff is None:
        return '找不到 ruff；先 `pip install -e ".[dev]"`。'
    for args in (["check", "."], ["format", "--check", "."]):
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
    mark = fingerprint(root)
    if not mark:
        return 0, ""
    state_path = _private_file(root, STATE_FILE)
    state = _load_state(state_path)
    mine = state.pop(session, {})  # re-added below, so the newest sessions come last
    if mine.get("gave_up") == mark:
        return 0, ""  # the owner was told about exactly these files already
    problem = lint_problems(root)
    if not problem and not tests_passed(root, mark):
        problem = "目前的程式還沒有一次完整、全綠的 `pytest`（不帶參數）；改過檔案就要重跑。"
    if not problem:
        return 0, ""
    tries = (mine.get("tries", 0) if again else 0) + 1
    gave_up = tries > MAX_TRIES
    state[session] = {"gave_up": mark} if gave_up else {"tries": tries}
    state = dict(list(state.items())[-KEEP_SESSIONS:])
    state_path.write_text(json.dumps(state), encoding="utf-8")
    if gave_up:
        return 0, f"收工檢查試了 {MAX_TRIES} 次還沒過，先放行；這份程式不算完成。\n{problem}"
    return 2, (
        f"收工檢查（第 {tries}／{MAX_TRIES} 次）：{problem}\n"
        "修好再收工。不要為了通過而改測試的期望值；需要主人決定或沒辦法跑時，直接說明還沒驗證什麼。"
    )


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp932 etc.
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
