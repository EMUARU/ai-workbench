"""How much a run of passes proves (chat and research quality, ADR 0021).

Expected values come from the binomial model: with n independent runs and
zero failures, the one-sided upper confidence bound on the failure rate p
solves (1 - p)^n = 1 - confidence.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai_workbench.evals.bounds import runs_needed, zero_failure_upper_bound


def test_known_values():
    assert zero_failure_upper_bound(10) == pytest.approx(0.2589, abs=1e-4)
    assert zero_failure_upper_bound(29) == pytest.approx(0.0981, abs=1e-4)
    assert runs_needed(0.10) == 29
    assert runs_needed(0.26) == 10


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        zero_failure_upper_bound(0)
    with pytest.raises(ValueError):
        runs_needed(0.0)
    with pytest.raises(ValueError):
        zero_failure_upper_bound(5, confidence=1.0)


@given(st.floats(min_value=0.001, max_value=0.9), st.sampled_from([0.8, 0.9, 0.95, 0.99]))
def test_runs_needed_is_the_smallest_n_that_proves_the_rate(rate, confidence):
    n = runs_needed(rate, confidence)
    assert zero_failure_upper_bound(n, confidence) <= rate
    if n > 1:
        assert zero_failure_upper_bound(n - 1, confidence) > rate
