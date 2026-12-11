"""What the secretary knows about: items to tell the owner about."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass
from enum import IntEnum


class Urgency(IntEnum):
    INFO = 0  # morning brief only
    NORMAL = 1  # next daytime check-in
    URGENT = 2  # next check-in, at the top
    CRITICAL = 3  # also during quiet hours


@dataclass(frozen=True)
class Item:
    source: str  # github, mail, calendar, commitment, quota, platform
    key: str  # stable identity within the source (issue url, message id ...)
    title: str
    urgency: Urgency = Urgency.INFO
    detail: str = ""
    url: str = ""
    when: str = ""  # ISO time the item is about (due, start), if any
    untrusted: bool = False  # text came from outside (mail, calendar invites)

    @property
    def fingerprint(self) -> str:
        """Same thing at the same urgency = same fingerprint, so it is told once."""
        raw = f"{self.source}|{self.key}|{int(self.urgency)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict:
        data = asdict(self)
        data["urgency"] = int(self.urgency)
        data["fingerprint"] = self.fingerprint
        return data
