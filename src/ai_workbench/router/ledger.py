"""Quota ledger records.

Recording rules (from the design):
- a missing value stays blank (``None``), never zero;
- a value that could not be checked is ``UNVERIFIED``;
- zero is recorded only when zero was actually observed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import Enum, StrEnum


class Unverified(Enum):
    """Marker for a value that could not be checked."""

    UNVERIFIED = "unverified"


UNVERIFIED = Unverified.UNVERIFIED

Reading = float | Unverified | None


class Window(StrEnum):
    FIVE_HOUR = "5h"
    WEEKLY = "weekly"


class Purpose(StrEnum):
    EVAL = "eval"
    DAILY = "daily"


@dataclass(frozen=True)
class LedgerReading:
    """One quota reading for one provider, window and purpose on one day.

    ``used_pct`` is the share of the window used, from 0 to 100.
    """

    day: date
    provider: str
    window: Window
    purpose: Purpose
    used_pct: Reading = None
    note: str = ""

    def __post_init__(self) -> None:
        if isinstance(self.used_pct, int | float) and not 0 <= self.used_pct <= 100:
            raise ValueError(f"used_pct must be within 0-100, got {self.used_pct}")
        if not self.provider:
            raise ValueError("provider is required")

    def to_cell(self) -> str:
        """Render ``used_pct`` as a ledger cell: blank, 'unverified', or the number."""
        if self.used_pct is None:
            return ""
        if self.used_pct is UNVERIFIED:
            return UNVERIFIED.value
        return f"{self.used_pct:g}"
