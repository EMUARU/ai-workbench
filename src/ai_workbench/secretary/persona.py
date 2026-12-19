"""Who the service team says it is: role names, theme, how the owner is addressed.

ADR 0020 decision 7: themes change identity only. This module turns the
``[persona]`` section of ``secretary.toml`` into display names and nothing
else; routing, approvals, scopes and job names never read it.

Without a ``[persona]`` section, or with an invalid one, everything reads as
it did before (祕書 / 老闆), so a laptop that is already running is unchanged.
Names are short plain words: anything that could carry an instruction into
the standing orders (new lines, Markdown, links, HTML comments, punctuation,
invisible or direction-changing characters) makes the whole persona fall back.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ai_workbench.secretary.config import SecretaryConfig

ROLES = (
    "chief_of_staff",
    "resources",
    "specialists",
    "verification",
    "permissions",
    "operations",
)

THEMES: dict[str, tuple[str, ...]] = {
    "default": ("總管", "資源", "專員", "驗收", "權限", "維運"),
    "manor": ("執事", "管家", "女僕", "侍從長", "門房", "工匠"),
    "office": ("幕僚長", "財務", "專員", "品管", "權限", "資訊"),
}

LEGACY_CHIEF = "祕書"
LEGACY_OWNER = "老闆"
MAX_NAME = 12

# Letters and digits of any script, inner single spaces and a middle dot.
# str.isalnum() is checked per character below; this only bounds the shape.
_SHAPE = re.compile(r"^\S(?:[ ]?\S)*$")
_EXTRA = {"·", "・"}


def valid_name(value: object) -> bool:
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_NAME:
        return False
    if not _SHAPE.match(value):
        return False
    return all(ch.isalnum() or ch == " " or ch in _EXTRA for ch in value)


@dataclass(frozen=True)
class Persona:
    names: dict[str, str] = field(default_factory=dict)
    owner: str = LEGACY_OWNER
    themed: bool = False
    problems: tuple[str, ...] = ()

    @property
    def chief(self) -> str:
        return self.names.get("chief_of_staff", LEGACY_CHIEF)


LEGACY = Persona()


def from_config(cfg: SecretaryConfig) -> Persona:
    """The persona to show; the legacy one when unset or when anything is invalid."""
    theme, names, owner = cfg.theme, cfg.names, cfg.owner_title
    if not theme and not names and not owner:
        return LEGACY
    problems: list[str] = []
    theme = theme or "default"
    if theme not in THEMES:
        problems.append(f"persona.theme：沒有這個主題（可用 {', '.join(THEMES)}）")
        theme = "default"
    chosen = dict(zip(ROLES, THEMES[theme], strict=True))
    if not isinstance(names, dict):
        problems.append("persona.names 要是一個表格")
        names = {}
    for role, value in names.items():
        if role not in ROLES:
            problems.append(f"persona.names：有不認得的職責（可用 {', '.join(ROLES)}）")
        elif not valid_name(value):
            problems.append(f"persona.names.{role}：名字只能是 1–{MAX_NAME} 個文字或數字")
        else:
            chosen[role] = value
    if owner and not valid_name(owner):
        problems.append(f"persona.owner_title：稱呼只能是 1–{MAX_NAME} 個文字或數字")
    if problems:
        return Persona(problems=tuple(problems))
    return Persona(names=chosen, owner=owner or LEGACY_OWNER, themed=True)
