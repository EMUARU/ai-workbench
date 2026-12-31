"""Machine checks for the agents-and-skills strategy (ADRs 0029 and 0030, and their proof in
docs/proofs/agents-and-skills.md).

1. Gates: every route by which unapproved skill text can reach an agent is prevented or
   noticed, and each of the four gates is needed for that.
2. Trial: a skill that does nothing is kept at most 9 times in 256, however hard the tasks are.
3. Learning: in the life of a skill version, only scanned and tried text from our own evidence
   takes effect, the shelf stays within its size, and what is switched off can come back.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace
from math import exp

import pytest

# ---------------------------------------------------------------- 1. the four gates

GATES = {"install_policy", "allowlist", "hashes", "propose"}
UNNOTICED, NOTICED, PREVENTED = 0, 1, 2
# Which gate prevents each route; None: no gate does. As observed or documented on OpenClaw
# 2026.12.10 (``scripts/e2e_skill_gates.py`` repeats the observations).
PREVENTED_BY = {
    "install or update under an approved name": "install_policy",
    "file with a new name": "allowlist",
    "file that takes an approved name": None,
    "lesson learned in the background": "propose",
    "lesson saved in a turn": None,
}


def outcome(route: str, on: set[str], stays: bool = True) -> int:
    """``stays``: the file is still there at the next comparison, in a folder doctor watches."""
    if PREVENTED_BY[route] in on:
        return PREVENTED
    return NOTICED if "hashes" in on and stays else UNNOTICED


def test_every_route_is_prevented_or_noticed():
    result = {route: outcome(route, GATES) for route in PREVENTED_BY}
    assert min(result.values()) == NOTICED
    assert {r for r, o in result.items() if o == NOTICED} == {
        "file that takes an approved name",
        "lesson saved in a turn",
    }


def test_what_is_gone_before_the_next_comparison_leaves_no_trace():
    """The limit of the promise above; only the two routes that no gate prevents have it."""
    missed = {r for r in PREVENTED_BY if outcome(r, GATES, stays=False) == UNNOTICED}
    assert missed == {"file that takes an approved name", "lesson saved in a turn"}


@pytest.mark.parametrize("gate", sorted(GATES))
def test_no_gate_is_decorative(gate):
    without = GATES - {gate}
    worse = [r for r in PREVENTED_BY if outcome(r, without) < outcome(r, GATES)]
    assert worse
    if gate == "hashes":
        assert any(outcome(r, without) == UNNOTICED for r in worse)


# ---------------------------------------------------------------- 2. the trial


def kept(with_skill: list[float], without: list[float]) -> float:
    """Exact chance that the skill passes at least three tasks more than without it."""
    chances = {0: 1.0}
    for p, step in [(p, 1) for p in with_skill] + [(p, -1) for p in without]:
        new: dict[int, float] = {}
        for diff, chance in chances.items():
            new[diff + step] = new.get(diff + step, 0) + chance * p
            new[diff] = new.get(diff, 0) + chance * (1 - p)
        chances = new
    return sum(chance for diff, chance in chances.items() if diff >= 3)


def test_a_useless_skill_is_kept_at_most_nine_times_in_256():
    steps = [i / 10 for i in range(11)]
    for tasks in itertools.combinations_with_replacement(steps, 4):
        assert kept(list(tasks), list(tasks)) <= 9 / 256 + 1e-12, tasks
    assert kept([0.5] * 4, [0.5] * 4) == pytest.approx(9 / 256)  # the bound is reached
    # The bound is for one trial. That is why the same text gets only one.
    one_of_two = 1 - (1 - 9 / 256) ** 2
    assert one_of_two == pytest.approx(0.069, abs=0.0005)


@pytest.mark.parametrize(
    ("before", "after", "chance"), [(0.1, 0.9, 0.81), (0.2, 0.8, 0.50), (0.4, 0.6, 0.11)]
)
def test_only_large_effects_are_found(before, after, chance):
    assert kept([after] * 4, [before] * 4) == pytest.approx(chance, abs=0.005)


# ---------------------------------------------------------------- 3. skills that learn

CAP = 2  # small, so that the search is complete; the argument does not depend on the number


@dataclass(frozen=True)
class Version:
    stage: str = "draft"  # draft, active, off
    outside: bool = True  # text that came out of reading outside content
    scanned: bool = False
    tried: bool = False
    others: int = CAP  # other skills on the shelf
    in_git: bool = False
    failed: bool = False  # switched off for failures, and not tried since


GUARDS = {"scan", "trial", "rewrite", "cap", "git", "retry"}


def steps(v: Version, on: set[str]):
    """Everything the platform may do with one version."""
    if v.stage == "draft":
        yield replace(v, scanned=True)
        yield replace(v, tried=True, failed=False)
        # Written anew: other text, so it is scanned and tried again.
        yield replace(v, outside=False, scanned=False, tried=False)
    if v.others:
        yield replace(v, others=v.others - 1)  # another one leaves the shelf
    if v.others + (v.stage == "active") < CAP or "cap" not in on and v.others <= CAP:
        yield replace(v, others=v.others + 1)  # another one arrives
    may = (
        v.stage != "active"
        and (v.scanned or "scan" not in on)
        and (v.tried or "trial" not in on)
        and (not v.outside or "rewrite" not in on)
        and (v.others < CAP or "cap" not in on)
    )
    if may:
        yield replace(v, stage="active", in_git="git" in on)
    if v.stage == "active":
        yield replace(v, stage="off")  # not used, or no room: the same text may come back
        if "retry" in on:  # two failures: a draft again, so it is scanned and tried again
            yield replace(v, stage="draft", scanned=False, tried=False, failed=True)
        else:
            yield replace(v, stage="off", failed=True)


def broken(on: set[str]) -> set[str]:
    seen, todo, found = {Version()}, [Version()], set()
    while todo:
        v = todo.pop()
        if v.stage == "active":
            found |= {"a"} if not (v.scanned and v.tried) else set()
            found |= {"b"} if v.outside else set()
            found |= {"c"} if v.others + 1 > CAP else set()
            found |= {"e"} if v.failed and v.tried else set()
        if v.stage == "off" and not v.in_git:
            found.add("d")
        for new in steps(v, on):
            if new not in seen:
                seen.add(new)
                todo.append(new)
    assert any(v.stage == "active" for v in seen)  # a good skill does get in
    return found


def test_learned_skills_keep_the_five_invariants():
    assert broken(GUARDS) == set()


@pytest.mark.parametrize(
    ("guard", "invariant"),
    [("scan", "a"), ("trial", "a"), ("rewrite", "b"), ("cap", "c"), ("git", "d"), ("retry", "e")],
)
def test_every_learning_guard_is_needed(guard, invariant):
    assert broken(GUARDS - {guard}) == {invariant}


@pytest.mark.parametrize(
    ("every_days", "flat", "ours"), [(7, 0.014, 0.014), (30, 0.37, 0.050), (91, 0.72, 0.050)]
)
def test_thirty_days_is_too_short_for_monthly_work(every_days, flat, ours):
    assert exp(-30 / every_days) == pytest.approx(flat, abs=0.005)
    assert exp(-max(30, 3 * every_days) / every_days) == pytest.approx(ours, abs=0.001)


def test_replay_rarely_refuses_a_good_change():
    refused = 1 - (1 - 0.1**2) ** 5
    assert refused == pytest.approx(0.049, abs=0.001)
    # An edit that changes nothing: the old version fails again, the new one passes twice.
    assert max(p**2 * (1 - p) for p in (i / 300 for i in range(301))) <= 4 / 27 + 1e-12
    slips_through = 1 - 0.8**2  # a case that fell to 20%
    assert slips_through == pytest.approx(0.36)
    runs = 3 + 5 * 2
    assert runs == 13 and runs * 2 == 26  # percent of a week when one run costs 2
    assert runs >= 6 * 2  # a merge: six kept cases, each repeated once at most
    assert 52 * 9 / 256 < 1.9  # useless skills let in per year, at one trial a week


def test_a_useless_token_saver_is_kept_at_most_once_in_sixteen():
    # Doing nothing makes both runs of a task alike, so for every pair of amounts the lot
    # decides which one was "with". At most one of the two orders saves 20%.
    for one, other in itertools.product(range(1, 41), repeat=2):
        assert (one <= 0.8 * other) + (other <= 0.8 * one) <= 1
    assert 0.5**4 == 1 / 16
    # That needs a lot of its own for each task: with one lot for all four it is 1 in 2.
    costs = [(8, 10)] * 4  # which run is cheaper is the same in every task
    orders = list(itertools.product((0, 1), repeat=4))
    wins = [o for o in orders if all(c[i] <= 0.8 * c[1 - i] for c, i in zip(costs, o, strict=True))]
    assert len(wins) / len(orders) == 1 / 16
    shared = [o for o in orders if len(set(o)) == 1]
    assert sum(o in wins for o in shared) / len(shared) == 1 / 2
    per_year = 52 / 16
    assert per_year == pytest.approx(3.3, abs=0.06)


@pytest.mark.parametrize(
    ("every_days", "keep_days", "chance"), [(7, 30, 0.51), (30, 90, 0.46), (30, 30, 0.996)]
)
def test_chance_of_one_wrong_removal_in_a_year(every_days, keep_days, chance):
    times = {7: 52, 30: 12}[every_days]
    assert 1 - (1 - exp(-keep_days / every_days)) ** times == pytest.approx(chance, abs=0.005)


@pytest.mark.parametrize(("calls", "warm", "cold"), [(20, 5_700, 21_400), (5, 20_000, 82_500)])
def test_when_a_subagent_pays_for_itself(calls, warm, cold):
    fixed, result, cached, output = 34_750, 1_000, 0.1, 5
    for price, threshold in ((cached, warm), (1, cold)):
        read = result + (price * fixed + (output + 1) * result) / (cached * calls)
        assert read == pytest.approx(threshold, rel=0.01)
