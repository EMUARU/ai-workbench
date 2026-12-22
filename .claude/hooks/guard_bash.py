"""PreToolUse hook: stop shell commands this project never lets an agent run.

Claude Code sends the tool call as JSON on stdin. Exit 2 blocks the call and the
reason on stderr goes back to the model; exit 0 lets the normal permission rules
decide. This is a second line of defence (Digital Agency guidebook §2.3.2 ③):
string matching can be dodged, so the main controls stay the permission rules,
branch protection on GitHub, and keeping sign-ins out of reach.

Commands are tokenised (quotes respected) and checked one simple command at a
time, so text inside a quoted argument, e.g. ``git log --grep='gh pr merge'``,
is not mistaken for a command.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import PurePosixPath, PureWindowsPath

PROTECTED_BRANCHES = ("main", "master")
SEPARATORS = {";", "&&", "||", "|", "&", "\n", "(", ")"}
SHELLS = {"sh", "bash", "zsh", "dash", "pwsh", "powershell", "cmd"}
PREFIXES = {"sudo", "env", "command", "exec", "nohup", "time", "&"}
KEYWORDS = {"if", "then", "else", "elif", "do", "while", "until", "!", "{", "}", "fi", "done"}
GIT_OPTIONS_WITH_VALUE = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_NAME = re.compile(
    r"^(?:\.env(?:\..+)?|auth[\w.-]*\.json|token[\w.-]*\.json|.*credentials.*"
    r"|id_(?:rsa|ed25519|ecdsa)\w*|.*\.(?:pem|key|p12|pfx|secrets?))$",
    re.I,
)
_SECRET_DIRS = {"secrets", ".ssh", ".gnupg", ".aws"}
DOWNLOADERS = {"curl", "wget", "iwr", "irm", "invoke-webrequest", "invoke-restmethod"}
RUNNERS = SHELLS | {"iex", "invoke-expression", "python", "python3", "py"}

BLOCK_PUSH_MAIN = "不能 push 到 main／master；開分支、發 PR（AGENTS.md「分支與 PR」）。"
BLOCK_FORCE = (
    "強制 push、--mirror、--all 會改寫或覆蓋遠端分支；本專案禁止（AGENTS.md「不能做的事」）。"
)
BLOCK_SECRET = "這個指令碰到登入資料或密鑰檔；代理不得讀取或傳送（AGENTS.md「安全」）。"  # noqa: S105 - a message, not a password
BLOCK_DOWNLOAD = "下載後直接執行的指令不允許；先下載、讀過再決定。"
BLOCK_LANE = "付費通道只有主人能打開（ADR 0009）。"
BLOCK_RM = "刪除根目錄、家目錄或整個資料夾的指令不允許。"
BLOCK_DISCARD = (
    "git reset --hard 和 git clean 會丟掉救不回來的修改；本專案禁止。"
    "要復原就用 git revert 或 git stash；真的要丟，請主人自己執行。"
)
BLOCK_UNPARSED = "看不懂這個指令的引號，為安全起見擋下；請改寫成較簡單的形式。"


def _program(word: str) -> str:
    name = PureWindowsPath(word).name if "\\" in word else PurePosixPath(word).name
    name = name.lower()
    return name[:-4] if name.endswith(".exe") else name


def _split_lines(command: str) -> str:
    """Join backslash continuations, drop heredoc bodies, and turn newlines that are
    outside quotes into ';' so each line is its own command."""
    command = command.replace("\r", "").replace("\\\n", " ")
    out, quote, i, heredoc, runs_body = [], None, 0, None, False
    lines_after: list[str] = []
    while i < len(command):
        ch = command[i]
        if quote:
            if ch == quote:
                quote = None
            out.append(ch)
        elif ch in "'\"":
            quote = ch
            out.append(ch)
        elif command.startswith("<<<", i):  # here-string, not a heredoc
            out.append(" ")
            i += 3
            continue
        elif command.startswith("<<", i):
            m = re.match(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", command[i:])
            if m:
                heredoc = m.group(1)
                line_start = "".join(out).rsplit(";", 1)[-1]
                runs_body = any(
                    _program(w) in RUNNERS
                    for w in re.split(r"[\s|]+", line_start + command[i:].split("\n", 1)[0])
                    if w
                )
                out.append(" ")
                i += m.end()
                continue
            out.append(ch)
        elif ch == "#" and (not out or out[-1] in " \t;|&("):  # comment to end of line
            j = command.find("\n", i)
            i = len(command) if j < 0 else j
            continue
        elif ch == "\n":
            out.append(" ; ")
            if heredoc:  # the body is data, unless the line feeds it to a shell
                rest = command[i + 1 :].split("\n")
                for k, line in enumerate(rest):
                    if line.strip() == heredoc:
                        body, lines_after = rest[:k], rest[k + 1 :]
                        break
                else:
                    raise ValueError("heredoc without its closing line")
                command = "\n".join((body if runs_body else []) + lines_after)
                i, heredoc = 0, None
                continue
        else:
            out.append(ch)
        i += 1
    if quote:
        raise ValueError("unbalanced quote")
    if heredoc:
        raise ValueError("heredoc without its closing line")
    return "".join(out)


def _tokens(command: str) -> list[str]:
    # Non-POSIX mode keeps backslashes (Windows paths); quotes are stripped below.
    lexer = shlex.shlex(command, posix=False, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = []
    for token in lexer:
        if len(token) >= 2 and token[0] == token[-1] and token[0] in "'\"":
            token = token[1:-1]
        elif token[:1] in "'\"" or token[-1:] in "'\"" and len(token) == 1:
            raise ValueError("unbalanced quote")
        tokens.append(token.replace('"', "").replace("'", ""))  # HEAD:"main" -> HEAD:main
    return tokens


def _simple_commands(command: str) -> list[tuple[list[str], str]]:
    """Simple commands with the separator that follows each (e.g. '|')."""
    commands, current = [], []
    for token in _tokens(_split_lines(command)):
        if token in SEPARATORS or set(token) <= set(";&|()<>"):
            if current:
                commands.append((current, token))
            current = []
        else:
            current.append(token)
    if current:
        commands.append((current, ""))
    return commands


def _strip_prefixes(words: list[str]) -> list[str]:
    while words and (
        _ASSIGNMENT.match(words[0]) or _program(words[0]) in PREFIXES or words[0] in KEYWORDS
    ):
        words = words[1:]
    return words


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


def _check_git(args: list[str], cwd: str | None) -> str | None:
    # skip git's global options (-C dir, -c key=val, --git-dir=...)
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in GIT_OPTIONS_WITH_VALUE else 1
    if i >= len(args):
        return None
    action, rest = args[i], args[i + 1 :]
    if action == "push":
        return _check_git_push(rest, cwd)
    # git accepts shortened long options: --har is --hard
    options = rest[: rest.index("--")] if "--" in rest else rest  # after -- come file names
    hard = any(w.startswith("--ha") and "--hard".startswith(w) for w in options)
    if action == "clean" or (action == "reset" and hard):
        return BLOCK_DISCARD
    return None


def _check_git_push(rest: list[str], cwd: str | None) -> str | None:
    for word in rest:
        if word in ("--force", "--mirror", "--all") or word.startswith("--force="):
            return BLOCK_FORCE
        if re.fullmatch(r"-[A-Za-z]*f[A-Za-z]*", word):
            return BLOCK_FORCE
    positional = [w for w in rest if not w.startswith("-")]
    refspecs = positional[1:]
    for ref in refspecs:
        if ref.startswith("+"):
            return BLOCK_FORCE
        if ref == ":":  # "matching" push: every branch with the same name, main included
            return BLOCK_PUSH_MAIN
        dest = ref.split(":")[-1].removeprefix("refs/heads/")
        if dest == "HEAD" or (":" not in ref and dest == "@"):
            dest = _current_branch(cwd) or ""
        if dest in PROTECTED_BRANCHES:
            return BLOCK_PUSH_MAIN
    if not refspecs and _current_branch(cwd) in PROTECTED_BRANCHES:
        return BLOCK_PUSH_MAIN
    return None


def _touches_secret(words: list[str]) -> bool:
    for word in words:
        for part in re.split(r"[=,]", word):
            if not part:
                continue
            path = PureWindowsPath(part) if "\\" in part else PurePosixPath(part)
            name = path.name.lower()
            if _SECRET_NAME.match(name) and not name.endswith((".env.example", ".py")):
                return True
            if any(p.lower() in _SECRET_DIRS for p in path.parts[:-1]) or (
                path.name.lower() in _SECRET_DIRS
            ):
                return True
    return False


def _check_simple(words: list[str], cwd: str | None, depth: int) -> str | None:
    words = _strip_prefixes(words)
    if not words:
        return None
    prog, args = _program(words[0]), words[1:]
    if prog in SHELLS and depth < 3:
        for k, arg in enumerate(args):
            # -c, -lc, -ec ...; PowerShell -Command; cmd /c
            if re.fullmatch(r"-[a-z]*c[a-z]*", arg) or arg.lower() in ("-command", "/c", "/k"):
                inner = " ".join(args[k + 1 :]) if prog == "cmd" else " ".join(args[k + 1 : k + 2])
                reason = check(inner, cwd, depth + 1)
                if reason:
                    return reason
                break
    if prog == "eval" and depth < 3:  # eval runs its arguments as one command line
        reason = check(" ".join(args), cwd, depth + 1)
        if reason:
            return reason
    # git anywhere in the command line, also behind wrappers like `attribution run ... --`
    for k, word in enumerate(words):
        if _program(word) == "git":
            reason = _check_git(words[k + 1 :], cwd)
            if reason:
                return reason
    flags = [a for a in args if a.startswith("-")]
    recursive = any(
        re.fullmatch(r"-[a-zA-Z]*[rR][a-zA-Z]*", a) or a == "--recursive" for a in flags
    )
    force = any(re.fullmatch(r"-[a-zA-Z]*f[a-zA-Z]*", a) or a == "--force" for a in flags)
    broad = any(a in ("/", "/*", "~", "~/", "$HOME", "*", "C:\\", "C:/") for a in args)
    if prog == "rm" and recursive and force and broad:
        return BLOCK_RM
    if "ai_workbench.router.lane" in words:
        after = words[words.index("ai_workbench.router.lane") + 1 :]
        # argparse accepts options before the action: "--config r.toml on" is "on" too
        if "on" in after:
            return BLOCK_LANE
    if _touches_secret(args):
        return BLOCK_SECRET
    return None


def _drop_quoted_heredoc_bodies(command: str) -> str:
    """A heredoc with a quoted delimiter (<<'EOF') is literal text: no $(...) runs in it."""
    lines, out, end = command.split("\n"), [], None
    for line in lines:
        if end is not None:
            if line.strip() == end:
                out.append(line)
                end = None
            continue
        out.append(line)
        m = re.search(r"<<-?\s*(['\"])([A-Za-z_][A-Za-z0-9_]*)\1", line)
        if m:
            end = m.group(2)
    return "\n".join(out)


def _substitutions(command: str) -> list[str]:
    """Bodies of $(...) and `...` outside single quotes (they run even inside double quotes)."""
    unquoted = re.sub(r"'[^']*'", "''", _drop_quoted_heredoc_bodies(command))
    found = re.findall(r"\$\(([^()]*)\)", unquoted)
    found += re.findall(r"`([^`]*)`", unquoted)
    return found


def check(command: str, cwd: str | None = None, depth: int = 0) -> str | None:
    """Return the reason to block ``command``, or None to let it through."""
    if depth < 3:
        for inner in _substitutions(command):
            reason = check(inner, cwd, depth + 1)
            if reason:
                return reason
    try:
        commands = _simple_commands(command)
    except ValueError:
        return BLOCK_UNPARSED
    previous: tuple[list[str], str] | None = None
    for words, sep in commands:
        if previous and previous[1] == "|":
            first = _strip_prefixes(previous[0])
            this = _strip_prefixes(words)
            if (
                first
                and this
                and _program(first[0]) in DOWNLOADERS
                and _program(this[0]) in RUNNERS
            ):
                return BLOCK_DOWNLOAD
        reason = _check_simple(words, cwd, depth)
        if reason:
            return reason
        previous = (words, sep)
    return None


def main() -> int:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")  # Windows consoles default to cp932 etc.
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
