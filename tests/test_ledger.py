from datetime import UTC, date, datetime

import pytest

from ai_workbench.router.ledger import UNVERIFIED, LedgerReading, Purpose, Window
from ai_workbench.router.policy import can_auto_dispatch


def reading(pct):
    return LedgerReading(date(2026, 12, 11), "claude", Window.WEEKLY, Purpose.DAILY, pct)


def test_blank_is_not_zero():
    assert reading(None).to_cell() == ""
    assert reading(0).to_cell() == "0"
    assert reading(UNVERIFIED).to_cell() == "unverified"


def test_rejects_out_of_range():
    with pytest.raises(ValueError):
        reading(101)


@pytest.mark.parametrize(
    ("pct", "expected"),
    [(0, True), (69.9, True), (70, False), (95, False), (None, False), (UNVERIFIED, False)],
)
def test_auto_dispatch_stops_at_threshold(pct, expected):
    assert (
        can_auto_dispatch(pct, read_at=datetime.now(UTC), refreshed_for_dispatch=True) is expected
    )
