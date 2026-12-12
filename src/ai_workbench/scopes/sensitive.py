"""Spot notes that look private, so the general window can ask before saving them.

A word list, not a judge: it errs toward asking. The owner decides; nothing is moved
without them. Categories follow what people usually keep to themselves.
"""

from __future__ import annotations

import re

CATEGORIES: dict[str, list[str]] = {
    "health": [
        "醫生",
        "看診",
        "門診",
        "掛號",
        "診斷",
        "吃藥",
        "藥物",
        "處方",
        "住院",
        "手術",
        "病史",
        "憂鬱",
        "焦慮",
        "失眠",
        "諮商",
        "心理師",
        "精神科",
        "doctor",
        "diagnos",
        "prescription",
        "medication",
        "therapy",
        "therapist",
        "depress",
        "anxiety",
        "hospital",
    ],
    "relationships": [
        "分手",
        "離婚",
        "吵架",
        "前任",
        "曖昧",
        "交往",
        "暗戀",
        "外遇",
        "家暴",
        "breakup",
        "divorce",
        "girlfriend",
        "boyfriend",
        "affair",
    ],
    "money": [
        "負債",
        "欠債",
        "貸款",
        "薪水",
        "存款",
        "信用卡債",
        "破產",
        "借錢",
        "salary",
        "debt",
        "loan",
        "bankrupt",
        "bank balance",
    ],
    "identity": [
        "身分證",
        "護照號",
        "健保卡",
        "地址是",
        "住在",
        "生日是",
        "passport number",
        "home address",
        "social security",
    ],
    "sign_in": [
        "密碼",
        "驗證碼",
        "金鑰",
        "token",
        "password",
        "passcode",
        "secret key",
    ],
    "legal": ["官司", "被告", "警察局", "律師", "lawsuit", "arrested", "court case"],
}
ID_PATTERNS = [
    re.compile(r"\b[A-Z][12]\d{8}\b"),  # Taiwan national ID shape
    re.compile(r"\b09\d{2}-?\d{3}-?\d{3}\b"),  # Taiwan mobile number shape
]


def classify(text: str) -> set[str]:
    """Categories the text seems to touch. Empty set = nothing noticed."""
    lower = text.lower()
    found = {cat for cat, words in CATEGORIES.items() if any(w in lower for w in words)}
    if any(p.search(text) for p in ID_PATTERNS):
        found.add("identity")
    return found
