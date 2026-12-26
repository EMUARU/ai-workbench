"""The questions of the setup page: one table, with a default for each.

The page, the command line and the tests all read ``QUESTIONS``. An answer that is not
listed or has the wrong shape is refused here, before anything is written.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import secrets
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ai_workbench.secretary.persona import MAX_NAME, OWNER_TITLES, valid_name

GROUPS = {
    "ai": "你的 AI",
    "look": "稱呼與時間",
    "memory": "記憶與對話",
    "phone": "手機",
    "proactive": "主動幫忙",
    "more": "其他",
}
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_MODEL = re.compile(r"[a-z0-9-]+/[A-Za-z0-9._:-]+")
_REPO = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+")
_TOPIC = re.compile(r"[A-Za-z0-9_-]{24,64}")


@dataclass(frozen=True)
class Question:
    id: str
    group: str
    label: str
    default: object
    help: str = ""
    cost: str = ""  # what it takes: quota, money, a download, another app
    kind: str = "switch"  # switch | choice | text | time | list
    choices: tuple[tuple[str, str], ...] = ()
    needs: str = ""  # shown only while this other answer is on
    advanced: bool = False


QUESTIONS = (
    Question("chatgpt", "ai", "ChatGPT", False, "用你自己的 ChatGPT 訂閱"),
    Question("claude", "ai", "Claude", False, "用你自己的 Claude 訂閱（Pro 以上）"),
    Question(
        "auto_model", "ai", "依剩下的額度自動選模型", True,
        "兩家都有時才有作用。你在對話裡自己選過的模型一律照你的",
    ),
    Question("chatgpt_model", "ai", "ChatGPT 的模型", "", kind="text", needs="chatgpt",
             help="空白就用建議的", advanced=True),
    Question("claude_model", "ai", "Claude 的模型", "", kind="text", needs="claude",
             help="空白就用建議的", advanced=True),
    Question("assistant_name", "look", "總管的名字", "", "空白就叫「總管」", kind="text"),
    Question("owner_title", "look", "怎麼稱呼你", "老闆", kind="choice",
             choices=tuple((t, t) for t in OWNER_TITLES)),
    Question("theme", "look", "團隊的風格", "default", kind="choice",
             choices=(("default", "一般"), ("manor", "宅邸（執事、管家）"),
                      ("office", "辦公室（幕僚長、財務）"))),
    Question("timezone", "look", "時區", "", kind="text", help="例如 Asia/Taipei"),
    Question("quiet_start", "look", "安靜時段開始", "23:00", kind="time",
             help="這段時間只有最緊急的事會通知你"),
    Question("quiet_end", "look", "安靜時段結束", "08:00", kind="time"),
    Question("private", "memory", "私密對話分開", True,
             "多一個「私密」對話，一般對話讀不到它的記憶。裝好後先在小窗打開它，選一個 PIN"),
    Question("private_fallback", "memory", "私密對話也可以換另一家接手", False,
             "關著的話，平常那家的額度用完時私密對話要等", needs="private", advanced=True),
    Question("private_expire", "memory", "私密對話 30 天沒用就刪掉", False,
             "刪了不能復原，已經過期的打開當天就刪。一般對話刪掉後也只能在 10 分鐘內救回來",
             needs="private"),
    Question("facts", "memory", "記住你說過的事", True, "一件事一行，可以看、可以改、可以復原",
             "每段對話開頭最多 1,500 字，之後每則訊息最多多 600 字"),
    Question("cards", "memory", "每件事一張卡片", True, "講某件事時只帶那件事的紀錄，比較省額度"),
    Question("phone", "phone", "在手機上用", False, "用 Tailscale 連回這台電腦，別人連不到",
             "電腦和手機各裝一個免費的 App"),
    Question("push", "phone", "推播到手機", False, "只送短標題，內容留在這台電腦",
             "手機裝免費的 ntfy App"),
    Question("voice", "phone", "用說的（聽寫）", False,
             "在小窗按麥克風說話。聲音不離開這台電腦；沒有 NVIDIA 顯示卡也能用，但一句話要等十幾秒",
             "下載約 2 GB"),
    Question("reports", "proactive", "晨報、晚間收尾、週回顧", False, "",
             "每天用 2 次模型回合，週日 3 次"),
    Question("prep", "proactive", "期限前先把草稿準備好", False,
             "由一個只能搜尋和讀網頁的代理做，不會寄出任何東西。只用 ChatGPT",
             "會花額度；工作標題會拿去搜尋", needs="chatgpt"),
    Question("backup", "more", "每天備份在這台電腦", True, "留 14 天"),
    Question("github", "more", "提醒 GitHub 上等你的事", False,
             "例如 main 分支的檢查失敗", "要裝 GitHub CLI 並登入"),
    Question("github_repos", "more", "要看哪些 repo", [], "例如 me/project", kind="list",
             needs="github"),
)  # fmt: skip
BY_ID = {q.id: q for q in QUESTIONS}
# Learnt during setup, never asked.
LEARNT = {
    "github_login": "",
    "tailscale_login": "",
    "tailscale_name": "",
    "tailscale_port": 0,
    "ntfy_topic": "",
    "port": 0,
    "panel_port": 0,
}


def _windows_timezone() -> str:
    """Windows has names of its own; the ICU that comes with it (since 1903) knows ours."""
    name, error = ctypes.create_unicode_buffer(64), ctypes.c_int(0)
    icu = ctypes.WinDLL("icu", winmode=0x800)  # from the system folder only
    icu.ucal_getDefaultTimeZone(name, len(name), ctypes.byref(error))
    return name.value if error.value <= 0 else ""


def local_timezone() -> str:
    """The computer's IANA zone, or UTC when it cannot be told."""
    try:
        if sys.platform == "win32":
            name = _windows_timezone()
        else:
            name = os.path.realpath("/etc/localtime").split("zoneinfo/", 1)[1]
        ZoneInfo(name)
        return name
    except (AttributeError, IndexError, ZoneInfoNotFoundError, ValueError, OSError):
        return "UTC"


def defaults() -> dict:
    out = {q.id: (list(q.default) if q.kind == "list" else q.default) for q in QUESTIONS}
    return out | LEARNT | {"timezone": local_timezone()}


def problems(a: dict) -> dict[str, str]:
    """Question id -> what is wrong, in words for the page. Empty: the answers can be used."""
    bad = {}
    for key, value in a.items():
        q = BY_ID.get(key)
        if q is None:
            if key not in LEARNT:
                bad[key] = "不認得這一題"
            elif type(value) is not type(LEARNT[key]):
                bad[key] = "格式不對"
            continue
        want = {"switch": bool, "list": list}.get(q.kind, str)
        if type(value) is not want:
            bad[key] = "格式不對"
        elif q.kind == "choice" and value not in dict(q.choices):
            bad[key] = "請從清單裡選"
        elif q.kind == "time" and not _TIME.fullmatch(value):
            bad[key] = "請寫成 23:00 這樣"
        elif q.kind == "text" and (len(value) > 80 or not value.isprintable()):
            bad[key] = "太長，或有看不見的字"
    if bad:
        return bad
    if not (a["chatgpt"] or a["claude"]):
        bad["chatgpt"] = "至少選一家 AI"
    try:
        ZoneInfo(a["timezone"] or "?")
    except (ZoneInfoNotFoundError, ValueError, OSError):
        bad["timezone"] = "不認得這個時區，例如 Asia/Taipei"
    for key in ("chatgpt_model", "claude_model"):
        if a[key] and not _MODEL.fullmatch(a[key]):
            bad[key] = "要寫成「provider/模型」"
    if a["assistant_name"] and not valid_name(a["assistant_name"]):
        bad["assistant_name"] = f"1 到 {MAX_NAME} 個字，只能用文字和數字"
    if a["github_login"] and not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", a["github_login"]):
        bad["github_login"] = "格式不對"
    if not all(isinstance(r, str) and _REPO.fullmatch(r) for r in a["github_repos"]):
        bad["github_repos"] = "要寫成「帳號/名稱」"
    if a["ntfy_topic"] and not _TOPIC.fullmatch(a["ntfy_topic"]):
        bad["ntfy_topic"] = "格式不對"
    return bad


def complete(given: dict) -> dict:
    """``given`` over the defaults, with what setup makes up itself. Raises ValueError."""
    a = defaults() | given
    if bad := problems(a):
        raise ValueError("；".join(f"{BY_ID[k].label if k in BY_ID else k}：{v}"
                                  for k, v in bad.items()))  # fmt: skip
    if a["push"] and not a["ntfy_topic"]:
        a["ntfy_topic"] = f"aiw-{secrets.token_urlsafe(24)}"  # who knows it can read it
    return a


def load(file: Path) -> dict:
    """Saved answers. A question that is new since then gets its default."""
    if not file.exists():
        return defaults()
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except ValueError:
        raise ValueError(f"{file} 壞了。刪掉它就會從預設值重新選") from None
    if not isinstance(data, dict):
        raise ValueError(f"{file} 不是設定頁存的檔案")
    known = {k: v for k, v in data.items() if k in BY_ID or k in LEARNT}
    return defaults() | known


def _replace(tmp: Path, file: Path) -> None:
    for attempt in range(5):
        try:
            return os.replace(tmp, file)
        except PermissionError:  # Windows: somebody is reading it right now
            if attempt == 4:
                raise
            time.sleep(0.05)


def write(file: Path, text: str) -> None:
    """Whole or not at all; only the owner can read it."""
    file.parent.mkdir(parents=True, exist_ok=True)
    tmp = file.with_name(f".{file.name}.{os.getpid()}.{time.monotonic_ns()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        _replace(tmp, file)
    finally:
        tmp.unlink(missing_ok=True)


def save(file: Path, a: dict) -> None:
    write(file, json.dumps(a, ensure_ascii=False, indent=1) + "\n")
