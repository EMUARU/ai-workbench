"""Cross-provider dispatch rules and quota ledger (build week 3).

Decides which provider (GPT, Claude, Muse) gets a task based on task type
and remaining quota, and records usage in the ledger. Rotation between
accounts and fallback within one provider are left to OpenClaw's built-in
model failover. Only the data model and the stop rule
exist so far.
"""

from ai_workbench.router.ledger import LedgerReading, Unverified
from ai_workbench.router.policy import can_auto_dispatch

__all__ = ["LedgerReading", "Unverified", "can_auto_dispatch"]
