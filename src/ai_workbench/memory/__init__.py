"""Tiered memory (build week 4).

Tiers, from most to least durable:
- ``profile``: long-term preferences and standing rules;
- ``project``: per-project context (goals, decisions, conventions);
- ``episode``: notes from single conversations, summarized and pruned.

Memory content lives in the private data repo (encrypted), never here.
"""

from __future__ import annotations

from enum import StrEnum


class Tier(StrEnum):
    PROFILE = "profile"
    PROJECT = "project"
    EPISODE = "episode"


__all__ = ["Tier"]
