"""How much a run of passes proves about a failure rate (ADR 0021).

With n independent runs and zero failures, the one-sided upper confidence
bound on the failure rate p solves (1 - p)^n = 1 - confidence. Used to say
honestly what ten good chats or ten good research answers do and do not show.
"""

from __future__ import annotations

import math


def _check_confidence(confidence: float) -> None:
    if not 0.0 < confidence < 1.0:
        raise ValueError("confidence must be between 0 and 1")


def zero_failure_upper_bound(n: int, confidence: float = 0.95) -> float:
    """Highest failure rate still consistent with n passes out of n."""
    _check_confidence(confidence)
    if n < 1:
        raise ValueError("n must be >= 1")
    return 1.0 - (1.0 - confidence) ** (1.0 / n)


def runs_needed(max_rate: float, confidence: float = 0.95) -> int:
    """Fewest consecutive passes that show the failure rate is at most max_rate."""
    _check_confidence(confidence)
    if not 0.0 < max_rate < 1.0:
        raise ValueError("max_rate must be between 0 and 1")
    n = max(1, math.ceil(math.log(1.0 - confidence) / math.log(1.0 - max_rate)))
    # Guard against floating-point error at the boundary, in both directions.
    while n > 1 and zero_failure_upper_bound(n - 1, confidence) <= max_rate:
        n -= 1
    while zero_failure_upper_bound(n, confidence) > max_rate:
        n += 1
    return n
