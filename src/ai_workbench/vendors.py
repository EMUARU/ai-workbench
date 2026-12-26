"""The AI vendors the platform works with: one table, changed in settings, not in code.

Each vendor says how to sign in, how to tell the sign-in still works, and where its
allowance is read. ``[vendors.<id>]`` in secretary.toml changes a built-in vendor, turns
one on or off, or adds a new one (docs/vendors.md). The usage report, the hourly
sign-in check and the desktop sign-in menu all follow this table. Which vendor gets work
is a separate, stricter setting: ``[accounts.<id>]`` in router.toml.

``python -m ai_workbench.vendors --config secretary.toml`` opens the sign-in menu.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import shutil
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field, fields
from datetime import UTC, datetime, timedelta
from pathlib import Path

from ai_workbench.doctor.system import System
from ai_workbench.router import usage
from ai_workbench.router.dispatch import FIVE_HOUR_FULL_PCT

OK, FAILED, UNKNOWN = "ok", "failed", "unknown"
WINDOWS = ("5h", "daily", "weekly", "monthly")
DEFAULT_WINDOWS = ("5h", "weekly")
_ID = re.compile(r"[a-z0-9][a-z0-9_-]*")
_WINDOW_KEYS = {"used", "left", "reset"}


@dataclass(frozen=True)
class Vendor:
    id: str
    name: str = ""  # shown in pushes and the menu
    plan_name: str = ""  # shown in the usage report (empty: name)
    enabled: bool = True
    quota: bool = True  # has an allowance of its own to report
    login: list[str] = field(default_factory=list)  # the person signs in with this
    check: list[str] = field(default_factory=list)  # exit 0 = signed in
    signed_in: list[str] = field(default_factory=list)  # if set, exit 0 must also say one
    signed_out: list[str] = field(default_factory=list)  # text that proves signed out
    watch: bool = True  # push when the sign-in stops working
    openclaw: str = ""  # provider id in ``openclaw status --usage``
    # Prints the allowance as JSON. With ``openclaw`` set too, it runs only when OpenClaw
    # has no reading.
    usage_cmd: list[str] = field(default_factory=list)
    line: str = ""  # the output is one JSON object per line: use the last with this key
    # window -> dotted paths into that JSON: used or left (percent), and reset
    windows: dict[str, dict[str, str]] = field(default_factory=dict)
    as_of: str = ""  # path to when the numbers were taken
    reason: str = ""  # path to why there are no numbers
    idle_reason: str = ""  # the reason that only means "not used yet in this window"

    @property
    def label(self) -> str:
        return self.plan_name or self.name or self.id

    @property
    def short(self) -> str:
        return self.name or self.id


# Claude Code's own report (SDKUsageReport in its docs, marked experimental there). It
# started no model turn on the laptop (2.1.353, 2026-12-22). Never through a shell: Git Bash
# turns "/usage" into a path, and that is then sent to the model as a question. Safe mode
# keeps hooks and MCP servers from starting every time.
_CLAUDE_USAGE = [
    *("claude", "-p", "/usage", "--safe-mode", "--no-session-persistence"),
    *("--output-format", "stream-json", "--verbose"),
]
_CLAUDE_LIMITS = "usage_report.rate_limits.limits"
_MUSE_USAGE = ["muse", "usage", "--json"]
BUILTIN: dict[str, dict] = {
    "chatgpt": {
        "name": "ChatGPT（OpenClaw）",
        "plan_name": "ChatGPT Plus（OpenClaw 主力）",
        # With more than one agent OpenClaw refuses to guess whose sign-in this is. "main" is
        # the shared one: the other agents read it (OpenClaw auth-credential-semantics.md).
        "login": ["openclaw", "models", "auth", "login", "--provider", "openai", "--agent", "main"],
        "openclaw": "openai",
    },
    "codex": {
        "name": "Codex",
        "quota": False,  # shares the ChatGPT allowance
        "login": ["codex", "login"],
        "check": ["codex", "login", "status"],
        "signed_in": ["logged in"],
        "signed_out": ["not logged in"],
    },
    "claude": {
        "name": "Claude",
        "plan_name": "Claude Pro",
        "login": ["claude", "auth", "login"],
        "check": ["claude", "auth", "status"],
        "watch": False,  # its sign-in has an end date: secretary/claude_reminder.py
        "openclaw": "anthropic",
        "usage_cmd": _CLAUDE_USAGE,
        "line": "usage_report",
        "windows": {
            "5h": {
                "used": f"{_CLAUDE_LIMITS}.kind=session.percent",
                "reset": f"{_CLAUDE_LIMITS}.kind=session.resets_at",
            },
            "weekly": {
                "used": f"{_CLAUDE_LIMITS}.kind=weekly_all.percent",
                "reset": f"{_CLAUDE_LIMITS}.kind=weekly_all.resets_at",
            },
        },
    },
    "muse": {
        "name": "Muse",
        "login": ["muse", "login"],
        "check": _MUSE_USAGE,
        "signed_out": ["credential_rejected"],
        "usage_cmd": _MUSE_USAGE,
        "windows": {
            "5h": {
                "used": "allowance.window.usedPercent",
                "reset": "allowance.window.resetsAtMs",
            },
            "weekly": {
                "used": "allowance.weekly.usedPercent",
                "reset": "allowance.weekly.resetsAtMs",
            },
        },
        "as_of": "allowance.asOfMs",
        "reason": "reason",
        "idle_reason": "server_sent_no_usage",
    },
    # Not subscribed (2026-12-20). Commands are from Google's docs for the Antigravity CLI
    # and have not been run here. Nothing is run on a timer: polling the CLI from a program
    # is reported as unsupported on consumer plans (docs/usage.md, ADR 0022), so there is no
    # ``usage_cmd`` and the owner types readings in; without one the allowance is unknown.
    "gemini": {
        "name": "Gemini",
        "enabled": False,
        "login": ["agy", "login"],
        "check": ["agy", "login", "--status"],  # after signing in from the menu
        "watch": False,
    },
}


def resolve(overrides: dict | None = None) -> dict[str, Vendor]:
    """Built-in vendors with ``[vendors.<id>]`` laid over them, key by key."""
    overrides = overrides or {}
    out = {}
    for vid in [*BUILTIN, *(v for v in overrides if v not in BUILTIN)]:
        raw = overrides.get(vid, {})
        if not isinstance(raw, dict):
            raise ValueError(f"[vendors.{vid}] must be a table")
        if not _ID.fullmatch(vid) or vid == "local":
            raise ValueError(f"[vendors.{vid}] id must be lower-case letters, digits, _ or -")
        base = dict(BUILTIN.get(vid, {}))
        if {"usage_cmd", "windows"} <= raw.keys():
            base.pop("line", None)  # how the built-in command prints, not the owner's
        out[vid] = _vendor(vid, {**base, **raw})
    return out


def _vendor(vid: str, raw: dict) -> Vendor:
    kinds = {f.name: str(f.type) for f in fields(Vendor) if f.name != "id"}
    for key, value in raw.items():
        kind = kinds.get(key)
        if kind is None:
            raise ValueError(f"unknown key vendors.{vid}.{key}")
        good = {
            "str": isinstance(value, str),
            "bool": isinstance(value, bool),
            "list[str]": isinstance(value, list) and all(isinstance(x, str) for x in value),
        }.get(kind, isinstance(value, dict))
        if not good:
            raise ValueError(f"vendors.{vid}.{key} has the wrong type")
    for window, paths in raw.get("windows", {}).items():
        if window not in WINDOWS:
            raise ValueError(f"vendors.{vid}.windows: {window!r} is not one of {WINDOWS}")
        if (
            not isinstance(paths, dict)
            or not set(paths) <= _WINDOW_KEYS
            or not all(isinstance(p, str) and p for p in paths.values())
            or len(paths) != 2
            or "reset" not in paths
        ):
            raise ValueError(f"vendors.{vid}.windows.{window} needs used or left, and reset")
    return Vendor(id=vid, **raw)


def enabled(vendors: dict[str, Vendor]) -> list[Vendor]:
    return [v for v in vendors.values() if v.enabled]


def report_names(vendors: dict[str, Vendor]) -> dict[str, str]:
    names = {v.id: v.label for v in enabled(vendors) if v.quota}
    return {**names, "local": usage.PROVIDERS["local"]}


# --- reading the allowance and the sign-in ------------------------------------


def _exe(name: str, openclaw: str) -> str | None:
    return shutil.which(openclaw if name == "openclaw" else name)


def _status(vendor: Vendor, rc: int, text: str) -> str:
    """FAILED needs the vendor's own words: a failed command may just be the network."""
    text = text.lower()
    if any(s.lower() in text for s in vendor.signed_out):
        return FAILED
    said_so = not vendor.signed_in or any(s.lower() in text for s in vendor.signed_in)
    return OK if rc == 0 and said_so else UNKNOWN


def _label(cmd: list[str]) -> str:
    """How the ledger names a command: the program and its first word that is no option."""
    return " ".join([cmd[0], *[x for x in cmd[1:] if not x.startswith("-")][:1]])


def read(system: System, vendor: Vendor, openclaw: str) -> tuple[list[dict], str, str]:
    """Ledger rows, why something is missing ("" if nothing is), and the sign-in status.

    Neither command starts a model turn. A vendor read through OpenClaw only gets its
    check run here.
    """
    rows: list[dict] = []
    why, status = "", UNKNOWN
    if vendor.usage_cmd:
        res, why = _run(system, vendor.usage_cmd, openclaw)
        if res is not None:
            status = _status(vendor, res.rc, res.out + res.err)
            cmd = _label(vendor.usage_cmd)
            if _turn_used(res.out):
                why = f"{vendor.short} 讀額度時{MODEL_TURN}，先停一天"  # also when it failed
            elif status == FAILED:
                why = f"{vendor.short} 登入已失效"
            elif vendor.line and res.timed_out:
                # The output is lost, and a real report takes seconds: it may be a question
                # that the model was still answering.
                why = f"{cmd} 逾時，可能{MODEL_TURN}，先停一天"
            elif res.rc != 0:
                why = f"{cmd} 逾時" if res.timed_out else f"{cmd} 結束碼 {res.rc}"
            else:
                rows, why = readings(vendor, res.out, system.now())
    if vendor.check and vendor.check != vendor.usage_cmd:
        res, _ = _run(system, vendor.check, openclaw)
        status = UNKNOWN
        if res is not None:
            status = _status(vendor, res.rc, res.out + res.err)
    elif not vendor.check:
        status = UNKNOWN
    return rows, why, status


_AUTH_ERROR = re.compile(
    r"\b(401|unauthori[sz]ed|invalid[_ ](grant|token)|(sign|log)[- ]?in again|please (sign|log) in"
    r"|not (signed|logged) in|re-?authenticate"
    r"|(token|session|credentials?|login)\W+(\w+\W+)?(expired|revoked|rejected))\b",
    re.IGNORECASE,
)


def openclaw_sign_in(data: dict, vendor: Vendor, missing: bool) -> str:
    """Sign-in status of a vendor that only OpenClaw reads.

    OpenClaw leaves a vendor out when it has no usable sign-in for it (docs/usage.md), and
    puts an error on it when a call failed; that error only counts when it is about
    signing in, since it may as well be an outage.
    """
    if not missing:
        return OK
    found = [
        p
        for p in (data.get("usage") or {}).get("providers") or []
        if str(p.get("provider", "")).lower() == vendor.openclaw
    ]
    errors = " ".join(str(p.get("error") or "") for p in found)
    return FAILED if not found or _AUTH_ERROR.search(errors) else UNKNOWN


def _run(system: System, cmd: list[str], openclaw: str):
    exe = _exe(cmd[0], openclaw)
    if not exe:
        return None, f"這台電腦找不到 {cmd[0]}"
    try:
        return system.run([exe, *cmd[1:]], 45), ""
    except OSError as exc:
        return None, f"{cmd[0]} 無法啟動：{type(exc).__name__}"


def _get(data: object, path: str) -> object:
    """``a.b.0.c`` -> data["a"]["b"][0]["c"], or None.

    ``kind=x`` in a list means its first object whose ``kind`` is ``x``.
    """
    for key in path.split(".") if path else ():
        if isinstance(data, dict):
            data = data.get(key)
        elif isinstance(data, list) and key.isdigit() and int(key) < len(data):
            data = data[int(key)]
        elif isinstance(data, list) and "=" in key:
            name, _, want = key.partition("=")
            data = next((x for x in data if isinstance(x, dict) and x.get(name) == want), None)
        else:
            return None
    return data if path else None


def _time(value: object) -> datetime | None:
    """ISO text, or a Unix time in seconds or milliseconds."""
    if isinstance(value, str):
        return usage._parse_time(value)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        return datetime.fromtimestamp(value / 1000 if value > 1e11 else value, UTC)
    except (OverflowError, OSError, ValueError):
        return None


MODEL_TURN = "用掉了模型回合"


def _json_lines(text: str) -> list:
    out = []
    for line in text.splitlines():
        with contextlib.suppress(ValueError):
            out.append(json.loads(line))
    return out


def _turn_used(text: str) -> bool:
    """Whether the output says a model turn was used, in any of Claude Code's JSON formats."""
    try:
        data = json.loads(text)
    except ValueError:
        data = _json_lines(text)
    found = [x for x in (data if isinstance(data, list) else [data]) if isinstance(x, dict)]
    turns = [x.get("num_turns") for x in found]
    return any(isinstance(n, int) and n > 0 for n in turns)


def _pick_line(text: str, key: str) -> dict | None:
    """The last JSON line holding ``key``."""
    found = [x for x in _json_lines(text) if isinstance(x, dict) and key in x]
    return found[-1] if found else None


def readings(vendor: Vendor, text: str, now: datetime) -> tuple[list[dict], str]:
    """Ledger rows from the vendor's own JSON, and what is missing.

    No numbers means "unknown", never 0% (ADR 0003). The same goes for an old reading and
    for a window whose reset time has passed. A full window counts without a reset time:
    leaving it out would let work through. Full means where the router stops.
    """
    if not vendor.windows:
        return [], f"{vendor.short} 還沒設定要讀哪些欄位"
    if vendor.line:
        data = _pick_line(text, vendor.line)
        if data is None:
            return [], f"{vendor.short} 的輸出看不懂"
    else:
        try:
            data = json.loads(text)
        except ValueError:
            try:
                data = usage.parse_openclaw(text)
            except ValueError:
                return [], f"{vendor.short} 的輸出看不懂"
    why_none = _get(data, vendor.reason)
    if why_none:
        if why_none == vendor.idle_reason:
            return [], f"{vendor.short} 沒給數字（新的視窗還沒用過時會這樣）"
        return [], f"{vendor.short} 沒給數字：{usage._one_line(why_none)}"
    as_of = now
    if vendor.as_of:
        taken = _time(_get(data, vendor.as_of))
        if taken is None or now - taken > timedelta(hours=usage.STALE_HOURS):
            return [], f"{vendor.short} 給的是舊讀數"
        as_of = min(taken, now)
    rows = []
    for window, paths in vendor.windows.items():
        pct = _get(data, paths.get("used") or paths["left"])
        reset = _time(_get(data, paths.get("reset", "")))
        if isinstance(pct, bool) or not isinstance(pct, int | float) or not 0 <= pct < 1000:
            continue
        if "left" in paths:
            if pct > 100:
                continue
            pct = 100 - pct
        pct = min(pct, 100)  # over the limit is still full; the router refuses to read 101
        full = FIVE_HOUR_FULL_PCT if window == "5h" else 100
        if (reset is None and pct < full) or (reset is not None and reset <= now):
            continue
        rows.append(
            {
                "date": as_of.isoformat(timespec="seconds"),
                "provider": vendor.id,
                "window": window,
                "purpose": "daily",
                "used_pct": f"{pct:g}",
                "reset_at": reset.isoformat(timespec="minutes") if reset else "",
                "source": _label(vendor.usage_cmd),
            }
        )
    missing = [w for w in vendor.windows if w not in {r["window"] for r in rows}]
    why = f"{vendor.short} 沒給這些視窗的有效數字：{'、'.join(missing)}" if missing else ""
    return rows, why


# --- the sign-in menu ---------------------------------------------------------


def sign_in(vendor: Vendor, openclaw: str) -> bool:
    """Run the vendor's own sign-in in this window, then check it. The person signs in."""
    exe = _exe(vendor.login[0], openclaw)
    if not exe:
        print(f"這台電腦找不到 {vendor.login[0]}，要先安裝。")
        return False
    print("照著畫面或瀏覽器的指示按同意就好。")
    try:
        # The command comes from the owner's own settings.
        if subprocess.run([exe, *vendor.login[1:]]).returncode != 0:  # noqa: S603
            return False
        if not vendor.check:
            return True
        check = _exe(vendor.check[0], openclaw)
        if not check:
            return False
        res = subprocess.run(  # noqa: S603
            [check, *vendor.check[1:]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"無法完成：{type(exc).__name__}")
        return False
    return _status(vendor, res.returncode, res.stdout + res.stderr) == OK


def menu(
    vendors: dict[str, Vendor], openclaw: str, ask: Callable[[str], str] | None = None
) -> None:
    ask = ask or input
    items = [v for v in enabled(vendors) if v.login]
    while True:
        print("\n要重新登入哪一家？")
        for i, v in enumerate(items, 1):
            print(f"  {i}. {v.short}")
        try:
            pick = ask("輸入數字後按 Enter（直接按 Enter 結束）：").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not pick:
            return
        if not (pick.isascii() and pick.isdigit() and 1 <= int(pick) <= len(items)):
            print("請輸入清單裡的數字。")
            continue
        vendor = items[int(pick) - 1]
        if sign_in(vendor, openclaw):
            print(f"{vendor.short} 登入成功。")
        else:
            print(f"{vendor.short} 沒有登入成功，可以再選一次重試。")


def main(argv: list[str] | None = None) -> int:
    from ai_workbench.secretary.config import load_config  # noqa: PLC0415 - avoids a cycle

    p = argparse.ArgumentParser(prog="python -m ai_workbench.vendors", description="Sign in again")
    p.add_argument("--config", type=Path, help="secretary.toml")
    cfg = load_config(p.parse_args(argv).config)
    menu(resolve(cfg.vendors), cfg.openclaw)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
