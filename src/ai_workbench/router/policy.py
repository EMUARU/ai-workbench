"""Dispatch rules for the router."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from ai_workbench.router.ledger import Reading, Unverified

DEFAULT_STOP_AT_PCT = 70.0


def can_auto_dispatch(
    weekly_used_pct: Reading,
    stop_at_pct: float = DEFAULT_STOP_AT_PCT,
    *,
    read_at: datetime | None = None,
    now: datetime | None = None,
    refreshed_for_dispatch: bool = False,
) -> bool:
    """Return True if a provider may still receive automatic dispatches this week.

    Automatic dispatch stops once weekly usage reaches ``stop_at_pct``.
    An unknown or unverified reading fails safe: no automatic dispatch.
    """
    now = now or datetime.now(UTC)
    if (
        not refreshed_for_dispatch
        or read_at is None
        or read_at.tzinfo is None
        or not timedelta(0) <= now - read_at <= timedelta(hours=1)
    ):
        return False
    if weekly_used_pct is None or isinstance(weekly_used_pct, Unverified):
        return False
    return weekly_used_pct < stop_at_pct
