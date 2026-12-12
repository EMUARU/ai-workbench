"""Cross-provider dispatch rules and quota ledger.

Decides which provider (ChatGPT/Codex, Claude, Muse, local model) gets a task
from its type and the latest quota readings, and records usage in the ledger.
Rotation between accounts and fallback within one provider are left to
OpenClaw's built-in model failover. See ``docs/router.md``.
"""

from ai_workbench.router.dispatch import Decision, RouterConfig, choose, route
from ai_workbench.router.ledger import LedgerReading, Unverified
from ai_workbench.router.policy import can_auto_dispatch

__all__ = [
    "Decision",
    "LedgerReading",
    "RouterConfig",
    "Unverified",
    "can_auto_dispatch",
    "choose",
    "route",
]
