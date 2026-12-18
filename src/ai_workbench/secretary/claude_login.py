"""Keep the Claude Code sign-in fresh, without a model turn.

Claude Code's access token lasts about eight hours. OpenClaw reads the Claude
quota with that token but never renews it, and it starts ``claude`` for a few
seconds to list models and then stops it. If that stop lands in the middle of a
renewal, the one-time refresh token can be spent without its replacement being
saved, and the next renewal signs the account out.

So the watcher renews first: shortly before expiry it starts ``claude``, sends
only the ``initialize`` request, and waits until the new token is on disk. The
process is never killed, and no second one starts while it is alive. If the
watcher itself is stopped during those seconds (shutdown), the pipe closes and
a renewal can still be cut short. Token values are never logged or returned.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

RENEW_BEFORE_S = 240  # Claude Code only renews in the last minutes before expiry
# A renewal is one web request. After ten minutes awake (time asleep is not counted)
# none can still be running, so input is closed and a later try gets a new process.
RENEW_TIMEOUT_S = 600
RETRY_FIRST_S = 60
RETRY_MAX_S = 900
POLL_S = 60
STEP_S = 0.5

# Held while renewing. The watcher takes it before its own `openclaw status`, because
# that command also starts `claude` and may stop it after ten seconds.
BUSY = threading.Lock()


@contextlib.contextmanager
def not_renewing(
    timeout_s: float = 900, path: Path | None = None, head_start_s: float = POLL_S + 30
) -> Iterator[None]:
    """Wait for a renewal to finish, but never hold the watcher up for good.

    When one is due but has not begun (start-up, or waking from sleep), the renewal
    thread gets a head start of one poll, so the caller cannot overtake it.
    """
    give_up = time.monotonic() + head_start_s
    while not BUSY.locked() and is_due(path) and time.monotonic() < give_up:
        time.sleep(min(STEP_S, head_start_s))
    got = BUSY.acquire(timeout=timeout_s)
    try:
        yield
    finally:
        if got:
            BUSY.release()


SIGNED_OUT = "signed out"
UNREADABLE = "unreadable"  # for example while another process is writing the file

# These would make Claude Code use another credential instead of the saved sign-in.
_CLEAR_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN")
_ARGS = [
    "--print", "--input-format", "stream-json", "--output-format", "stream-json",
    "--verbose", "--setting-sources", "user",
    "--settings", '{"disableAllHooks":true,"enabledPlugins":{}}',
    "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--tools", "",
]  # fmt: skip
_INITIALIZE = {
    "type": "control_request",
    "request_id": "renew-sign-in",
    "request": {"subtype": "initialize", "hooks": {}},
}


def credentials_path() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return (Path(base).resolve() if base else Path.home() / ".claude") / ".credentials.json"


def read_expiry(path: Path) -> float | str:
    """Expiry in epoch seconds of a complete sign-in, or SIGNED_OUT / UNREADABLE."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return SIGNED_OUT
    except Exception:  # noqa: BLE001 - a bad sample must never cut a renewal short
        return UNREADABLE
    oauth = data.get("claudeAiOauth") if isinstance(data, dict) else None
    if not isinstance(oauth, dict) or not oauth.get("accessToken") or not oauth.get("refreshToken"):
        return SIGNED_OUT
    expiry = oauth.get("expiresAt")
    if isinstance(expiry, bool) or not isinstance(expiry, int | float):
        return SIGNED_OUT
    try:
        seconds = float(expiry) / 1000
    except OverflowError:
        return SIGNED_OUT
    return seconds if math.isfinite(seconds) else SIGNED_OUT


def is_due(path: Path | None = None) -> bool:
    """True when there is a sign-in and it has expired or is about to."""
    expiry = read_expiry(path or credentials_path())
    return isinstance(expiry, float) and expiry - time.time() <= RENEW_BEFORE_S


def _settled_expiry(path: Path, tries: int = 5, pause_s: float = 1.0) -> float | str:
    """Like read_expiry, but a file caught mid-write gets a few more chances."""
    for _ in range(tries - 1):
        value = read_expiry(path)
        if isinstance(value, float):
            return value
        time.sleep(pause_s)
    return read_expiry(path)


def renew(path: Path, command: str | None = None, timeout_s: float = RENEW_TIMEOUT_S) -> str:
    """Let Claude Code renew its own sign-in. Returns a short result, never a token.

    Blocks until the process has exited, so a caller can never start a second one.
    """
    command = command or shutil.which("claude")
    if not command:
        return "claude CLI 不存在"
    before = _settled_expiry(path)
    if not isinstance(before, float):
        return "登入檔讀不到或已登出，沒有啟動換新"

    def is_new(value: float | str) -> bool:
        return isinstance(value, float) and value > max(before, time.time())

    env = {k: v for k, v in os.environ.items() if k not in _CLEAR_ENV}
    if env.get("CLAUDE_CONFIG_DIR"):  # the process starts in another folder
        env["CLAUDE_CONFIG_DIR"] = str(Path(env["CLAUDE_CONFIG_DIR"]).resolve())
    proc = subprocess.Popen(  # noqa: S603 - fixed arguments, no shell
        [command, *_ARGS],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=Path.home(),
        env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        # An early exit breaks the pipe; the file says whether the renewal worked.
        with contextlib.suppress(OSError):
            proc.stdin.write(json.dumps(_INITIALIZE).encode() + b"\n")
            proc.stdin.flush()
        waited = 0.0
        while proc.poll() is None and not is_new(read_expiry(path)) and waited < timeout_s:
            time.sleep(STEP_S)
            waited += STEP_S
    finally:
        with contextlib.suppress(OSError):
            proc.stdin.close()  # end of input: it finishes by itself
        proc.wait()  # also after an error, so two can never overlap
    after = _settled_expiry(path)
    if is_new(after):
        return "已換新"
    if after == SIGNED_OUT:
        return "換新失敗，需要重新登入 Claude Code"
    return "登入檔暫時讀不到，稍後再試" if after == UNREADABLE else "還沒換新，稍後再試"


def _log(log: Path, text: str) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')} {text}\n")


def keep_fresh(
    log: Path,
    path: Path | None = None,
    renewer: Callable[[Path], str] = renew,
    stop: threading.Event | None = None,
    poll_s: float = POLL_S,
) -> None:
    """Loop for a daemon thread: renew the sign-in just before it expires."""
    stop = stop or threading.Event()
    failures = 0
    retry_at = 0.0
    while not stop.is_set():
        try:
            path = path or credentials_path()
            expiry = read_expiry(path)
            due = isinstance(expiry, float) and expiry - time.time() <= RENEW_BEFORE_S
            if not due:
                if isinstance(expiry, float):
                    failures, retry_at = 0, 0.0
            elif time.monotonic() >= retry_at:
                try:
                    with BUSY:
                        result = renewer(path)
                except Exception as exc:  # noqa: BLE001 - only the type: no secrets
                    result = f"換新出錯：{type(exc).__name__}"
                retry_at = time.monotonic() + min(RETRY_FIRST_S * 2**failures, RETRY_MAX_S)
                failures = min(failures + 1, 10)
                _log(log, result)
        except Exception as exc:  # noqa: BLE001 - e.g. disk full; this thread must not die
            with contextlib.suppress(Exception):
                print(f"claude sign-in watch failed: {type(exc).__name__}", file=sys.stderr)
        stop.wait(poll_s)
