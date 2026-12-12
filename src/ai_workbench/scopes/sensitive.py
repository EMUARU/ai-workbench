"""Spot notes that look private, so the general window can ask before saving them.

A word list, not a judge: it errs toward asking. The owner decides; nothing is moved
without them. Categories follow what people usually keep to themselves.
"""

from __future__ import annotations

import re

# fmt: off
CATEGORIES: dict[str, list[str]] = {
    "health": [
        "醫生", "看診", "門診", "掛號", "診斷", "吃藥", "藥物", "處方", "住院", "手術", "病史",
        "憂鬱", "焦慮", "失眠", "諮商", "心理師", "精神科",
        "doctor", "diagnosed", "diagnosis", "prescription", "medication", "therapy",
        "therapist", "depression", "depressed", "anxiety", "hospital",
    ],
    "relationships": [
        "分手", "離婚", "吵架", "前任", "曖昧", "交往", "暗戀", "外遇", "家暴",
        "breakup", "divorce", "girlfriend", "boyfriend", "affair",
    ],
    "money": [
        "負債", "欠債", "貸款", "薪水", "存款", "信用卡債", "破產", "借錢",
        "salary", "debt", "loan", "loans", "bankrupt", "bank balance",
    ],
    "identity": [
        "身分證", "護照號", "健保卡", "地址是", "住址", "我住在", "生日是",
        "passport number", "home address", "social security",
    ],
    "sign_in": ["密碼", "驗證碼", "金鑰", "password", "passcode", "secret key", "api token"],
    "legal": ["官司", "被告", "警察局", "律師", "lawsuit", "arrested", "court case"],
}
# fmt: on
# ASCII-only edges: Chinese characters count as word characters for \b, and IDs are
# usually written right after them ("身分證A123456789").
_EDGE_L, _EDGE_R = r"(?<![A-Za-z0-9])", r"(?![A-Za-z0-9])"
ID_PATTERNS = [
    re.compile(_EDGE_L + r"[A-Z][12]\d{8}" + _EDGE_R),  # Taiwan national ID shape
    re.compile(_EDGE_L + r"09\d{2}-?\d{3}-?\d{3}" + _EDGE_R),  # Taiwan mobile number
]
_ASCII_WORD = re.compile(r"[a-z ]+")


def _has(lower: str, word: str) -> bool:
    """Chinese words match as substrings; English words only as whole words."""
    if _ASCII_WORD.fullmatch(word):
        return re.search(r"(?<![a-z])" + re.escape(word) + r"(?![a-z])", lower) is not None
    return word in lower


def classify(text: str) -> set[str]:
    """Categories the text seems to touch. Empty set = nothing noticed."""
    lower = text.lower()
    found = {cat for cat, words in CATEGORIES.items() if any(_has(lower, w) for w in words)}
    if any(p.search(text) for p in ID_PATTERNS):
        found.add("identity")
    return found
