"""The panel as one HTML file with made-up data, to try the look without the laptop."""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta

from ai_workbench.panel.server import STATIC
from ai_workbench.panel.view import VERSION


def sample(now: datetime) -> dict:
    """Made-up records. Times are written relative to ``now``."""

    def at(**delta: float) -> str:
        return (now + timedelta(**delta)).isoformat()

    def window(name: str, used: float, low: bool = False, **reset: float) -> dict:
        read = at(minutes=-4)
        return {
            "window": name,
            "used": used,
            "valid_until": at(minutes=56),
            "low": low,
            "reset_at": at(**reset),
            "last_used": used,
            "last_at": read,
            "last_reset": at(**reset),
            "maybe_full_until": "",
        }

    unread = {
        "used": None,
        "valid_until": "",
        "low": False,
        "reset_at": "",
        "last_reset": "",
        "maybe_full_until": "",
    }
    part = {"ok": True, "more": 0}
    needs = [
        {
            "kind": "decision",
            "id": "D1-1",
            "text": "週報草稿好了。要附上圖表，還是只留文字？",
            "options": ["附圖表，多一頁", "只留文字"],
            "recommend": 1,
            "untrusted": False,
        },
        {
            "kind": "decision",
            "id": "D1-2",
            "text": "民宿選哪一間？",
            "options": ["山腳那間，走路 8 分鐘", "河邊那間，便宜但要轉車"],
            "recommend": 1,
            "untrusted": False,
            "card": "C0101-4",
        },
        {
            "kind": "accept",
            "id": "W1-2",
            "text": "幫匯出功能補上測試",
            "where": "https://example.com/",
            "checks": 3,
        },
    ]
    quota = [
        {
            "id": "chatgpt",
            "name": "ChatGPT",
            "windows": [window("5h", 24, hours=3), window("weekly", 38, days=3)],
            "split": {"owner": 26, "platform": 12, "unknown": 0, "exact": True},
        },
        {
            "id": "claude",
            "name": "Claude",
            "windows": [window("5h", 12, hours=2), window("weekly", 81, True, days=2)],
            "split": {"owner": 60, "platform": 15, "unknown": 6, "exact": False},
        },
        {
            "id": "muse",
            "name": "Muse",
            "windows": [
                {"window": "5h", **unread, "last_used": None, "last_at": ""},
                {"window": "weekly", **unread, "last_used": 15, "last_at": at(hours=-5)},
            ],
            "split": None,
        },
    ]
    work = [
        {
            "id": "W1-3",
            "text": "整理研討會資料",
            "state": "running",
            "who": "claude",
            "returns": 0,
            "since": at(minutes=-18),
        },
        {
            "id": "W1-1",
            "text": "檢查備份能不能還原",
            "state": "executed",
            "who": "codex",
            "returns": 1,
            "since": at(minutes=-5),
        },
    ]
    none = {"space": "", "decided": [], "now": "", "next": "", "turn": "", "due": ""}
    promises = [
        none | {"id": "C0101-1", "text": "回覆讀書會時間", "due": at(hours=3), "platform": False},
        none | {"id": "C0101-2", "text": "整理發票", "due": at(days=2), "platform": False},
        none
        | {
            "id": "C0101-3",
            "text": "下週一前給你旅行的三個選項",
            "due": at(days=3),
            "platform": True,
            "space": "S1",
            "decided": ["12-20 三天兩夜", "12-21 不要自駕"],
            "now": "找到兩個，還差一個",
            "next": "比較交通時間",
            "turn": "platform",
        },
        none
        | {
            "id": "C0101-4",
            "text": "挑一間能帶貓的民宿",
            "platform": False,
            "space": "S1",
            "now": "剩兩間可以選",
            "next": "你選一間",
            "turn": "me",
        },
    ]
    outside = [
        {
            "id": "o1",
            "source": "calendar",
            "text": "[行程] 明天 10:00 看牙醫",
            "urgency": 0,
            "url": "",
            "when": at(days=1),
        },
        {
            "id": "o2",
            "source": "github",
            "text": "[等你審查] 讀書會網站#12 換首頁照片",
            "urgency": 1,
            "url": "https://example.com/12",
            "when": "",
        },
    ]
    return {
        "version": VERSION,
        "at": now.isoformat(),
        "chief": "總管",
        "owner": "老闆",
        "chat": True,
        "cards": True,
        "facts": True,
        "spaces": {**part, "items": [{"id": "S1", "name": "春天的旅行"}]},
        "voice": False,
        "speaker": False,
        "microsoft": False,
        "characters": {},
        "voice_credit": "",
        "chat_url": "",
        "needs": {**part, "items": needs},
        "quota": {**part, "items": quota},
        "work": {**part, "items": work},
        "promises": {**part, "items": promises},
        "outside": {**part, "items": outside},
        "platform": {**part, "items": []},
    }


def sample_talk(now: datetime) -> dict:
    """A made-up conversation, in the shape of ``chat.talk``."""

    def row(n: int, who: str, minutes: float, text: str) -> dict:
        at = (now - timedelta(minutes=minutes)).isoformat()
        none = {"sent": "", "photos": 0, "files": 0}
        return none | {"id": f"s{n}", "who": who, "text": text, "at": at}

    none = {"waiting": [], "more": False, "busy": False, "run": "", "saying": ""}
    compared = {"file": "", "name": "民宿比較.xlsx", "size": 18_400, "image": False}
    trip = {"card": "C0101-4", "title": "挑一間能帶貓的民宿", "space": "S1"}
    bills = {"card": "C0101-2", "title": "整理發票", "space": ""}
    return none | {
        "session": "sample",
        "messages": [
            row(1, "me", 95, "週報幫我整理一下，這週主要在弄匯出功能"),
            row(
                2,
                "them",
                94,
                "好，我會放三塊：\n\n- 做完的\n- 卡住的\n- 下週要做的\n\n數字從測試紀錄拿。",
            ),
            row(3, "me", 20, "圖表要放嗎？"),
            row(
                4,
                "them",
                19,
                "草稿好了。圖表能看出**匯出時間從 40 秒降到 12 秒**，"
                "但會多一頁。要不要放，等你決定。",
            ),
        ],
        "others": [
            none
            | bills
            | {
                "session": "sample-2",
                "messages": [
                    row(5, "me", 50, "發票照片我放在桌面那個資料夾"),
                    row(6, "them", 49, "看到了，共 14 張，2 張看不清楚。我先把清楚的打進表格。"),
                ],
            },
            none
            | trip
            | {
                "session": "sample-3",
                "messages": [
                    row(7, "me", 70, "民宿要能帶貓，離車站近一點"),
                    row(
                        8,
                        "them",
                        12,
                        "剩兩間：\n\n- **山腳那間**：8 分鐘\n- **河邊那間**：便宜，但要轉車\n\n"
                        "我建議山腳那間。",
                    )
                    | {"given": [compared]},
                ],
            },
        ],
    }


def _read(name: str) -> str:
    return (STATIC / name).read_text(encoding="utf-8")


def page(now: datetime) -> str:
    """The real page, styles and code in one file. ``app.js`` finds the sample and uses it
    in place of the server, moving its times so that they stay near the viewer's now."""
    icon = base64.b64encode((STATIC / "icon.svg").read_bytes()).decode()
    model = re.sub(r"^export ", "", _read("model.js"), flags=re.M)
    parts = (
        "draw.js",
        "photos.js",
        "voice.js",
        "files.js",
        "find.js",
        "kept.js",
        "chat.js",
        "app.js",
    )
    code = "".join(_read(name) for name in parts)
    code = re.sub(r"^export ", "", re.sub(r"^import [^;]*;\n", "", code, flags=re.M), flags=re.M)
    talk = json.dumps(sample_talk(now), ensure_ascii=False).replace("<", "\\u003c")
    data = json.dumps(sample(now), ensure_ascii=False).replace("<", "\\u003c")
    html = _read("index.html")
    html = re.sub(r"<link rel=\"(?:manifest|apple-touch-icon)\"[^>]*>\n", "", html)
    html = html.replace('href="icon.svg"', f'href="data:image/svg+xml;base64,{icon}"')
    html = html.replace(
        '<link rel="stylesheet" href="app.css">', f"<style>\n{_read('app.css')}</style>"
    )
    return html.replace(
        '<script type="module" src="app.js"></script>',
        f'<script type="application/json" id="sample">{data}</script>\n'
        f'<script type="application/json" id="sample-talk">{talk}</script>\n'
        f'<script type="module">\n{model}\n{code}</script>',
    )
