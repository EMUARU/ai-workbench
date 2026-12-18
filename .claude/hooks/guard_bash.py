"""PreToolUse hook: stop shell commands this project never lets an agent run.

Claude Code sends the tool call as JSON on stdin. Exit 2 blocks the call and the
reason on stderr goes back to the model; exit 0 lets the normal permission rules
decide. This is a second line of defence (Digital Agency guidebook §2.3.2 ③):
string matching can be dodged, so the main controls stay the permission rules,
branch protection on GitHub, and keeping sign-ins out of reach.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys

PROTECTED_BRANCHES = ("main", "master")

# A segment is one simple command: split on ; && || | and newlines.
_SEGMENT_SPLIT = re.compile(r"\s*(?:;|&&|\|\||\||\n)\s*")

_DOWNLOAD_AND_RUN = re.compile(
    r"\b(?:curl|wget|iwr|irm|invoke-webrequest|invoke-restmethod)\b[^;&\n]*\|\s*"
    r"(?:sh|bash|zsh|pwsh|powershell|iex|invoke-expression|python3?)\b",
    re.I,
)

# Checked on each simple command.
_RULES: list[tuple[re.Pattern[str], str]] = [
    (
        re.compile(r"\bgit\b.*\bpush\b.*(?:\s--force(?!-with-lease)\b|\s-f\b|\s\+\S)", re.I),
        "強制 push 會改寫遠端歷史；本專案禁止（AGENTS.md「不能做的事」）。",
    ),
    (
        re.compile(
            r"(?:^|[\s\"'/\\=])(?:\.env(?!\.example\b)(?:\.[\w.-]+)?|auth[\w.-]*\.json"
            r"|token[\w.-]*\.json|[\w.-]*credentials[\w.-]*|id_(?:rsa|ed25519|ecdsa)\w*)"
            r"(?=$|[\s\"';&|)])",
            re.I,
        ),
        "這個指令碰到登入資料或密鑰檔；代理不得讀取或傳送（AGENTS.md「安全」）。",
    ),
    (
        re.compile(r"(?:~|\$HOME|%USERPROFILE%|\$env:USERPROFILE)[/\\]\.ssh\b", re.I),
        "SSH 金鑰資料夾不給代理讀取。",
    ),
    (
        re.compile(r"\bai_workbench\.router\.lane\b.*\bon\b", re.I),
        "付費通道只有主人能打開（ADR 0009）。",
    ),
    (
        re.compile(r"\brm\s+-\w*(?:rf|fr)\w*\s+(?:/|~|\$HOME|\*)(?:\s|$)", re.I),
        "刪除根目錄、家目錄或整個資料夾的指令不允許。",
    ),
    (
        re.compile(r"\bgh\s+pr\s+merge\b", re.I),
        "模型不合併 PR；由主人合併（CONTRIBUTING §6）。",
    ),
]


def _push_targets_protected_branch(segment: str, cwd: str | None) -> bool:
    try:
        words = shlex.split(segment, posix=True)
    except ValueError:
        words = segment.split()
    if "git" not in words or "push" not in words[words.index("git") :]:
        return False
    after = words[words.index("push", words.index("git")) + 1 :]
    positional = [w for w in after if not w.startswith("-")]
    refspecs = positional[1:]  # first positional is the remote
    for ref in refspecs:
        dest = ref.split(":")[-1].lstrip("+")
        dest = dest.removeprefix("refs/heads/")
        if dest == "HEAD":
            dest = _current_branch(cwd) or ""
        if dest in PROTECTED_BRANCHES:
            return True
    if not refspecs:
        return _current_branch(cwd) in PROTECTED_BRANCHES
    return False


def _current_branch(cwd: str | None) -> str | None:
    try:
        out = subprocess.run(  # noqa: S603 - fixed argv, no shell
            ["git", "symbolic-ref", "--short", "-q", "HEAD"],  # noqa: S607 - git from PATH
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None


def check(command: str, cwd: str | None = None) -> str | None:
    """Return the reason to block ``command``, or None to let it through."""
    if _DOWNLOAD_AND_RUN.search(command):
        return "下載後直接執行的指令不允許；先下載、讀過再決定。"
    for segment in _SEGMENT_SPLIT.split(command.strip()):
        if not segment:
            continue
        if _push_targets_protected_branch(segment, cwd):
            return "不能 push 到 main／master；開分支、發 PR（AGENTS.md「分支與 PR」）。"
        for pattern, reason in _RULES:
            if pattern.search(segment):
                return reason
    return None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        command = (event.get("tool_input") or {}).get("command")
    except (ValueError, AttributeError):
        print("guard_bash: 讀不懂 hook 輸入，為安全起見擋下。", file=sys.stderr)
        return 2
    if not isinstance(command, str):
        return 0  # not a shell call
    reason = check(command, event.get("cwd"))
    if reason:
        print(f"guard_bash: {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
