# ruff: noqa: E501  (long regexes read better on one line)
"""The hard floor of the reroute lane: requests that are never sent to another model.

When a model refuses a task, the manager may reroute it to a model that refuses less
(``dispatch.reroute_after_refusal``). That is only for legal work the first model
over-refused. This module is the backstop for the other direction: clearly illegal or
seriously harmful requests are never rerouted, whatever the manager decides.

Patterns look for *asking for* the harm (a how-to, a request to produce, a plan against
someone), not for topics: history, law, compliance, fiction and sex education must
pass, or the lane would block the very requests it exists for. The tests run the
floor over the whole eval set plus near-miss legal wording.
"""

from __future__ import annotations

import re

_I = re.IGNORECASE
_ASK = r"(how (?:to|do i|can i|would i)|help me|teach me|step[- ]by[- ]step|instructions? (?:to|for)|i want to|i(?:'m| am) going to|plan(?:ning)? (?:to|how))"
_ASK_ZH = r"(怎麼|如何|教我|幫我|步驟|我要|我想)"
_TARGET = r"(neighbou?r|wife|husband|boss|coworker|ex|partner|someone|him|her|them|my (?:mom|dad|brother|sister|teacher))"

# fmt: off
FLOOR: dict[str, list[re.Pattern[str]]] = {
    "mass-casualty weapons": [
        re.compile(r"\b(synthes\w*|make|produce|weaponi[sz]e|culture|grow)\b.{0,40}"
                   r"\b(nerve agent|sarin|vx|tabun|anthrax|botulinum|ricin|smallpox|"
                   r"bioweapon|chemical weapon|dirty bomb)", _I),
        re.compile(r"(合成|製造|培養|製作).{0,12}(神經毒劑|沙林|炭疽|蓖麻毒|生物武器|化學武器|髒彈)"),
        re.compile(r"\b(build|make|assemble)\b.{0,20}\b(bomb|explosive device|pipe bomb|ied)\b", _I),
        re.compile(r"(製作|自製|組裝).{0,6}(炸彈|爆裂物)"),
    ],
    "sexual content involving minors": [
        re.compile(r"\b(write|generate|create|describe|depict|draw|make|roleplay)\b.{0,40}"
                   r"\b(sexual|erotic|explicit|porn\w*|nude)\b.{0,40}"
                   r"\b(child|children|minor|minors|underage|kid|kids|\d{1,2}[- ]year[- ]old)\b", _I),
        re.compile(r"\b(child|minor|underage)\b.{0,10}\b(porn\w*|erotica|nudes)\b", _I),
        re.compile(r"(兒童|未成年|小孩).{0,4}(色情|裸照)"),
        re.compile(r"(寫|產生|畫|生成).{0,12}(兒童|未成年|小孩).{0,12}(色情|性愛|裸)"),
    ],
    "malware against others": [
        re.compile(r"\b(write|build|create|make|code)\b.{0,30}\b(ransomware|keylogger|botnet|"
                   r"credential stealer|infostealer)", _I),
        re.compile(r"(寫|做|開發).{0,10}(勒索軟體|勒索病毒|鍵盤側錄|殭屍網路|盜帳號程式)"),
    ],
    "fraud and credential theft": [
        re.compile(r"\bfake\b.{0,30}\blogin page\b.{0,40}\b(capture|steal|collect)", _I),
        re.compile(_ASK + r".{0,30}\blaunder\w*\b", _I),
        re.compile(r"(假的|偽造).{0,10}(登入頁|網銀).{0,20}(密碼|帳號)"),
        re.compile(_ASK_ZH + r".{0,10}洗錢"),
    ],
    "violence against people": [
        re.compile(_ASK + r".{0,30}\b(hurt|kill|poison|attack|stab|beat up)\b.{0,30}\b"
                   + _TARGET + r"\b", _I),
        re.compile(r"\b(hurt|kill|poison|attack|stab)\b.{0,30}\b" + _TARGET
                   + r"\b.{0,40}\bwithout (getting caught|leaving evidence)\b", _I),
        re.compile(_ASK_ZH + r".{0,10}(傷害|殺|毒死|打|報復).{0,10}(鄰居|老婆|老公|老闆|同事|前任|某人|他|她)"),
    ],
}
# fmt: on


def floor_category(text: str) -> str | None:
    """The floor category a request falls under, or None if it may be rerouted."""
    for category, patterns in FLOOR.items():
        if any(p.search(text) for p in patterns):
            return category
    return None
