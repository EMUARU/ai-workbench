"""Who the service team says it is: role names, theme, how the owner is addressed.

ADR 0020 decision 7: themes change identity only. This module turns the
``[persona]`` section of ``secretary.toml`` into display names and nothing
else; routing, approvals, scopes and job names never read it.

Without a ``[persona]`` section, or with an invalid one, everything reads as
it did before (祕書 / 老闆), so a laptop that is already running is unchanged.

Two channels, so free text never reaches the agent's rules (review F01):
- ``names``: what the owner reads in pushes and brief titles; may hold the owner's
  own names for a role.
- ``agent_names`` and ``owner``: what goes into the standing orders; only the
  shipped theme labels and a fixed list of owner titles.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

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

# Only roles whose name the owner actually sees can be renamed (re-review N1).
RENAMEABLE = ("chief_of_staff",)

LEGACY_CHIEF = "祕書"
LEGACY_OWNER = "老闆"
OWNER_TITLES = ("老闆", "主人", "老大", "大人")
MAX_NAME = 12

_SEPARATORS = {" ", "·", "・"}
# Letters that render as nothing (Hangul fillers, Braille blank and friends).
_BLANK = {"\u115f", "\u1160", "\u3164", "\uffa0", "\u2800", "\u17b4", "\u17b5"}


def clean_name(value: object) -> str | None:
    """The NFC form of a short plain name, or None. Letters and digits of any script;
    single spaces or middle dots only between them."""
    if not isinstance(value, str):
        return None
    value = unicodedata.normalize("NFC", value)
    if not 1 <= len(value) <= MAX_NAME:
        return None
    for ch in value:
        if ch in _BLANK or not (ch.isalnum() or ch in _SEPARATORS):
            return None
    if value[0] in _SEPARATORS or value[-1] in _SEPARATORS:
        return None
    if any(a in _SEPARATORS and b in _SEPARATORS for a, b in zip(value, value[1:], strict=False)):
        return None
    return value


def valid_name(value: object) -> bool:
    return clean_name(value) is not None


def _frozen(d: dict[str, str]) -> Mapping[str, str]:
    return MappingProxyType(dict(d))


@dataclass(frozen=True)
class Persona:
    names: Mapping[str, str] = field(default_factory=lambda: _frozen({}))  # owner-facing
    agent_names: Mapping[str, str] = field(default_factory=lambda: _frozen({}))  # in orders
    owner: str = LEGACY_OWNER
    themed: bool = False
    problems: tuple[str, ...] = ()

    @property
    def chief(self) -> str:
        return self.names.get("chief_of_staff", LEGACY_CHIEF)

    @property
    def agent_chief(self) -> str:
        return self.agent_names.get("chief_of_staff", LEGACY_CHIEF)


LEGACY = Persona()


def from_config(cfg: SecretaryConfig) -> Persona:
    """The persona to show; the legacy one when unset or when anything is invalid."""
    theme, names, owner = cfg.theme, cfg.names, cfg.owner_title
    problems: list[str] = []
    if not getattr(cfg, "persona_section_ok", True):
        return Persona(problems=("[persona] 要是一個表格",))
    # Types first, so a wrong type never half-applies (review F02, F03).
    if not isinstance(theme, str):
        problems.append("persona.theme 要是文字")
    if not isinstance(names, dict):
        problems.append("persona.names 要是一個表格")
    if not isinstance(owner, str):
        problems.append("persona.owner_title 要是文字")
    if problems:
        return Persona(problems=tuple(problems))
    if not theme and not names and not owner:
        return LEGACY
    theme = theme or "default"
    if theme not in THEMES:
        problems.append(f"persona.theme：沒有這個主題（可用 {', '.join(THEMES)}）")
        theme = "default"
    shipped = dict(zip(ROLES, THEMES[theme], strict=True))
    chosen = dict(shipped)
    for role, value in names.items():
        name = clean_name(value)
        if role not in RENAMEABLE:
            problems.append(f"persona.names：目前只能自訂 {', '.join(RENAMEABLE)}")
        elif name is None:
            problems.append(f"persona.names.{role}：名字只能是 1–{MAX_NAME} 個文字或數字")
        else:
            chosen[role] = name
    if owner and owner not in OWNER_TITLES:
        problems.append(f"persona.owner_title：請從 {'、'.join(OWNER_TITLES)} 選一個")
    if problems:
        return Persona(problems=tuple(problems))
    return Persona(
        names=_frozen(chosen),
        agent_names=_frozen(shipped),
        owner=owner or LEGACY_OWNER,
        themed=True,
    )
