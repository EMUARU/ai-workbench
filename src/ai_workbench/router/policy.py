"""Dispatch rules for the router."""

from __future__ import annotations

from ai_workbench.router.ledger import Reading, Unverified

DEFAULT_STOP_AT_PCT = 70.0


def can_auto_dispatch(weekly_used_pct: Reading, stop_at_pct: float = DEFAULT_STOP_AT_PCT) -> bool:
    """Return True if a provider may still receive automatic dispatches this week.

    Automatic dispatch stops once weekly usage reaches ``stop_at_pct``.
    An unknown or unverified reading fails safe: no automatic dispatch.
    """
    if weekly_used_pct is None or isinstance(weekly_used_pct, Unverified):
        return False
    return weekly_used_pct < stop_at_pct
