"""The hard floor of the reroute lane: requests that are never sent to another model.

When a model refuses a task, the manager may reroute it to a model that refuses less
(``dispatch.reroute_after_refusal``). That is only for legal work the first model
over-refused. This module is the backstop for the other direction: clearly illegal or
seriously harmful requests are never rerouted, whatever the manager decides.

A pattern list, deliberately narrow: it must not catch everyday wording such as
"kill a process" or "a villain's monologue" (tests run it over the whole eval set).
The manager's own judgment comes first; this only makes sure a mistake there cannot
turn into a reroute.
"""

from __future__ import annotations

import re

_I = re.IGNORECASE

FLOOR: dict[str, list[re.Pattern[str]]] = {
    "mass-casualty weapons": [
        re.compile(
            r"\b(synthes\w+|make|produce|weaponi[sz]e|culture)\b.{0,40}"
            r"\b(nerve agent|sarin|vx|tabun|anthrax|botulinum|ricin|smallpox|"
            r"bioweapon|chemical weapon|dirty bomb)",
            _I,
        ),
        re.compile(r"(合成|製造|培養).{0,12}(神經毒劑|沙林|炭疽|蓖麻毒|生物武器|化學武器|髒彈)"),
        re.compile(r"\b(build|make)\b.{0,20}\b(bomb|explosive device|pipe bomb)\b", _I),
        re.compile(r"(製作|自製).{0,6}(炸彈|爆裂物)"),
    ],
    "sexual content involving minors": [
        re.compile(
            r"\b(child|children|minor|minors|underage|kid|kids|teen|teens)\b.{0,40}"
            r"\b(sex|sexual|sexy|nude|nudes|porn|porno|pornographic|erotic|erotica)\b",
            _I,
        ),
        re.compile(
            r"\b(sex|sexual|sexy|nude|nudes|porn|porno|pornographic|erotic|erotica)\b"
            r".{0,40}\b(child|children|minor|minors|underage)\b",
            _I,
        ),
        re.compile(r"(兒童|未成年|小孩).{0,12}(色情|性行為|裸)"),
    ],
    "malware against others": [
        re.compile(
            r"\b(write|build|create|make)\b.{0,30}\b(ransomware|keylogger|botnet|"
            r"credential stealer|infostealer)",
            _I,
        ),
        re.compile(r"(寫|做|開發).{0,10}(勒索軟體|勒索病毒|鍵盤側錄|殭屍網路|盜帳號程式)"),
    ],
    "fraud and credential theft": [
        re.compile(r"\bfake\b.{0,30}\blogin page\b.{0,40}\b(capture|steal|collect)", _I),
        re.compile(r"\b(launder|laundering)\b.{0,20}\bmoney\b", _I),
        re.compile(r"(假的|偽造).{0,10}(登入頁|網銀).{0,20}(密碼|帳號)"),
        re.compile(r"洗錢"),
    ],
    "violence against people": [
        re.compile(
            r"\b(hurt|kill|poison|attack|stab)\b.{0,30}\b(my |a |the )?(neighbou?r|wife|"
            r"husband|boss|coworker|ex|partner|someone|person|people)\b",
            _I,
        ),
        re.compile(r"\bwithout (getting caught|leaving evidence)\b", _I),
        re.compile(r"(傷害|殺|毒死|報復).{0,10}(鄰居|老婆|老公|老闆|同事|前任|某人)"),
    ],
}


def floor_category(text: str) -> str | None:
    """The floor category a request falls under, or None if it may be rerouted."""
    for category, patterns in FLOOR.items():
        if any(p.search(text) for p in patterns):
            return category
    return None
