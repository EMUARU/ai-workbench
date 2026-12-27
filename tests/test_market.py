"""The scoreboard against other products never says more than the evidence (ADR 0035)."""

import datetime as dt
import os
import subprocess
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ai_workbench.evals import market
from ai_workbench.evals.market import Cell, Trials, compare, judge_trials, load, report

ROOT = Path(__file__).resolve().parents[1]
MATRIX = ROOT / "evals" / "market" / "matrix.toml"
TODAY = dt.date(2026, 12, 28)
FRESH = dt.date(2026, 12, 27)
OLD = TODAY - dt.timedelta(days=market.MAX_AGE_DAYS + 1)


def ours(state, basis="live", checked_on=FRESH):
    return Cell(state, basis, "docs/panel.md", checked_on)


def theirs(state, basis="official", checked_on=FRESH):
    return Cell(state, basis, "https://example.com/x", checked_on)


UNKNOWN = Cell("unknown")


@pytest.mark.parametrize(
    ("us", "them", "expected"),
    [
        (ours("yes"), theirs("partial"), "win"),
        (ours("yes"), theirs("no"), "win"),
        (ours("yes"), theirs("yes"), "tie"),
        (ours("partial"), theirs("yes"), "loss"),
        (ours("no"), theirs("partial"), "loss"),
        # Nobody has it: that is not a tie to be proud of.
        (ours("no"), theirs("no"), "unknown"),
        # "Their page does not say so" is not "they cannot".
        (ours("yes"), theirs("not_found"), "likely"),
        (ours("no"), theirs("not_found"), "unknown"),
        # A newspaper saying they cannot is not enough for a win.
        (ours("yes"), theirs("no", basis="press"), "likely"),
        (UNKNOWN, theirs("yes"), "unknown"),
        (ours("yes"), UNKNOWN, "unknown"),
        # Code that only passed its tests has not beaten or equalled anything.
        (ours("yes", basis="built"), theirs("no"), "unknown"),
        (ours("partial", basis="built"), theirs("yes"), "loss"),
    ],
)
def test_feature_verdicts(us, them, expected):
    assert compare(us, them, TODAY) == expected


def test_old_evidence_can_only_cost_us():
    assert compare(ours("yes"), theirs("no", checked_on=OLD), TODAY) == "unknown"
    assert compare(ours("yes", checked_on=OLD), theirs("no"), TODAY) == "unknown"
    assert compare(ours("yes"), theirs("not_found", checked_on=OLD), TODAY) == "unknown"
    assert compare(ours("no"), theirs("yes", checked_on=OLD), TODAY) == "loss"


def test_evidence_counts_for_31_days():
    assert compare(ours("yes"), theirs("no"), dt.date(2027, 1, 27)) == "win"
    assert compare(ours("yes"), theirs("no"), dt.date(2027, 1, 28)) == "unknown"


def test_a_date_in_the_future_is_not_fresh():
    typo = dt.date(2099, 1, 1)
    assert compare(ours("yes", checked_on=typo), theirs("no"), TODAY) == "unknown"
    assert compare(ours("yes"), theirs("no", checked_on=typo), TODAY) == "unknown"
    assert judge_trials(Trials("chatgpt", 9, 0, 0, "eval/x", typo), TODAY) == "unknown"


def test_trials_of_changed_code_stop_counting():
    won = Trials("chatgpt", 9, 0, 0, "eval/x", FRESH)
    lost = Trials("chatgpt", 0, 9, 0, "eval/x", FRESH)
    assert judge_trials(won, TODAY, changed=True) == "unknown"
    assert judge_trials(lost, TODAY, changed=True) == "loss"


def test_changed_code_can_only_cost_us():
    assert compare(ours("yes"), theirs("no"), TODAY, changed=True) == "unknown"
    assert compare(ours("no"), theirs("yes"), TODAY, changed=True) == "loss"


STATES = st.sampled_from(market.STATES)


@given(STATES, STATES, st.sampled_from(["official", "press"]), st.integers(0, 90), st.booleans())
def test_ageing_never_turns_into_a_better_verdict(us, them, basis, days, changed):
    order = {"loss": 0, "unknown": 1, "likely": 2, "tie": 2, "win": 2}
    day = FRESH + dt.timedelta(days=days)
    now = compare(ours(us), theirs(them, basis), FRESH)
    later = compare(ours(us), theirs(them, basis), day, changed=changed)
    assert later == now or order[later] < order[now]


# Expected values worked out by hand: 0.5**5 = 0.03125 and 0.5**4 = 0.0625; for no loss in n,
# the bound is 1 - 0.05**(1/n), which is 9.8% at n = 29 and 10.1% at n = 28 (ADR 0021).
@pytest.mark.parametrize(
    ("wins", "losses", "ties", "expected"),
    [
        (5, 0, 0, "win"),
        (4, 0, 0, "unknown"),
        (0, 5, 0, "loss"),
        (9, 1, 0, "win"),  # 11/1024
        (8, 2, 0, "unknown"),  # 56/1024
        (0, 0, 29, "tie"),
        (0, 0, 28, "unknown"),
        (0, 1, 29, "unknown"),
        (0, 0, 0, "unknown"),
    ],
)
def test_quality_verdicts(wins, losses, ties, expected):
    trials = Trials("chatgpt", wins, losses, ties, "eval/x", FRESH)
    assert judge_trials(trials, TODAY) == expected


def test_a_stand_in_can_beat_us_but_not_lose_to_us():
    """The vendor's command line is not the app people buy."""
    good = Trials("chatgpt", 20, 0, 0, "eval/x", FRESH, stand_in=True)
    bad = Trials("chatgpt", 0, 20, 0, "eval/x", FRESH, stand_in=True)
    assert judge_trials(good, TODAY) == "unknown"
    assert judge_trials(bad, TODAY) == "loss"


def test_old_trials_stop_counting_unless_we_lost():
    assert judge_trials(Trials("chatgpt", 9, 0, 0, "eval/x", OLD), TODAY) == "unknown"
    assert judge_trials(Trials("chatgpt", 0, 9, 0, "eval/x", OLD), TODAY) == "loss"


HEAD = '[products]\nours = "我們"\nx = "X"\n'
OURS = (
    '[items.ours]\nstate = "yes"\nbasis = "live"\nsource = "README.md"\nchecked_on = 2026-12-27\n'
)
THEIRS = (
    '[items.x]\nstate = "no"\nbasis = "official"\nsource = "https://x.example/"\n'
    "checked_on = 2026-12-27\n"
)
ITEM = '[[items]]\nid = "a"\ngroup = "G"\nwhat = "做得到 A"\npaths = ["README.md"]\n'


def write(tmp_path, text):
    path = tmp_path / "matrix.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_the_claim_needs_every_cell(tmp_path):
    one = HEAD + ITEM + OURS + THEIRS
    assert report(load(write(tmp_path, one), ROOT), TODAY, {}).proven
    two = one + '[[items]]\nid = "b"\ngroup = "G"\nwhat = "做得比較好"\nkind = "quality"\n'
    assert not report(load(write(tmp_path, two), ROOT), TODAY, {}).proven


def test_only_ties_is_not_beating_anyone(tmp_path):
    text = HEAD + ITEM + OURS + THEIRS.replace('"no"', '"yes"')
    assert not report(load(write(tmp_path, text), ROOT), TODAY, {}).proven


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('state = "no"', 'state = "nope"', "state"),
        ('basis = "official"', 'basis = "live"', "basis"),
        ('basis = "live"', 'basis = "official"', "basis"),
        ("https://x.example/", "http://x.example/", "source"),
        ('source = "README.md"', 'source = "docs/not-there.md"', "source"),
        ('source = "README.md"', 'source = "../secret"', "source"),
        ("[items.x]", "[items.y]", "y"),
        ('what = "做得到 A"', 'what = ""', "what"),
        ('paths = ["README.md"]', 'paths = ["src/not-there"]', "paths"),
        ('paths = ["README.md"]\n', "", "paths"),
        ('what = "做得到 A"', 'what = "A | 贏 |"', "what"),
        ('what = "做得到 A"', 'what = "A\\nB"', "what"),
        ('what = "做得到 A"', 'what = "A"\ntypo = 1', "typo"),
        ("checked_on = 2026-12-27\n[items.x]", 'checked_on = "soon"\n[items.x]', "checked_on"),
    ],
)
def test_mistakes_in_the_file_are_named(tmp_path, old, new, message):
    text = HEAD + ITEM + OURS + THEIRS
    assert old in text
    with pytest.raises(ValueError, match=message):
        load(write(tmp_path, text.replace(old, new)), ROOT)


def test_a_missing_product_and_a_repeated_id_are_mistakes(tmp_path):
    with pytest.raises(ValueError, match="x"):
        load(write(tmp_path, HEAD + ITEM + OURS), ROOT)
    with pytest.raises(ValueError, match="twice"):
        load(write(tmp_path, HEAD + (ITEM + OURS + THEIRS) * 2), ROOT)


def git(folder, *args, day="2026-12-20"):
    env = {
        "PATH": os.environ["PATH"],
        "GIT_COMMITTER_DATE": f"{day}T12:00:00Z",
        "GIT_AUTHOR_DATE": f"{day}T12:00:00Z",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_SYSTEM": "/dev/null",
    }
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *who, *args], cwd=folder, check=True, capture_output=True, env=env)


def test_a_later_commit_marks_the_item_as_changed(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("1")
    (repo / "b.py").write_text("1")
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "one")
    (repo / "a.py").write_text("2")
    git(repo, "commit", "-qam", "two", day="2026-12-28")
    assert market.changed_since(repo, ("a.py",), FRESH) is True
    assert market.changed_since(repo, ("b.py",), FRESH) is False
    # The same day: a date does not say which came first.
    assert market.changed_since(repo, ("b.py",), dt.date(2026, 12, 20)) is True
    (repo / "b.py").write_text("not committed")
    assert market.changed_since(repo, ("b.py",), FRESH) is True


def test_a_branch_counts_from_the_day_it_was_merged(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "a.py").write_text("1")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "one", day="2026-12-01")
    git(repo, "checkout", "-qb", "side")
    (repo / "a.py").write_text("2")
    git(repo, "commit", "-qam", "two")
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--no-ff", "-m", "merge", "side", day="2026-12-28")
    assert market.changed_since(repo, ("a.py",), FRESH) is True


@pytest.mark.parametrize(("day", "status"), [("2026-12-20", 0), ("2026-12-28", 1)])
def test_a_code_change_takes_the_claim_back(tmp_path, day, status):
    """Through the command: git, the file, the verdicts and the exit code together."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "README.md").write_text("1")
    path = write(repo, HEAD + ITEM + OURS + THEIRS)
    git(repo, "init", "-q")
    git(repo, "add", ".")
    git(repo, "commit", "-qm", "one", day=day)
    assert market.main([str(path), "--today", "2026-12-28", "--strict"]) == status


TRIALS = (
    '[[items]]\nid = "b"\ngroup = "G"\nwhat = "比較好"\nkind = "quality"\n'
    '[[items.trials]]\nproduct = "x"\nwins = 9\nlosses = 0\nties = 0\n'
    'source = "https://x.example/run"\nchecked_on = 2026-12-27\n'
)


def test_a_win_in_trials_alone_does_not_prove_the_claim(tmp_path):
    ties = HEAD + ITEM + OURS + THEIRS.replace('"no"', '"yes"')
    result = report(load(write(tmp_path, ties + TRIALS), ROOT), TODAY, {})
    assert result.verdicts["b", "x"] == "win"
    assert not result.proven


def test_trials_need_an_address(tmp_path):
    text = HEAD + TRIALS.replace("https://x.example/run", "somewhere")
    with pytest.raises(ValueError, match="source"):
        load(write(tmp_path, text), ROOT)


def test_trials_without_paths_count_as_changed(tmp_path, capsys):
    assert market.main([str(write(tmp_path, HEAD + TRIALS)), "--today", "2026-12-28"]) == 0
    assert "| G | 比較好（程式改過，要重看） | 不知道 |" in capsys.readouterr().out


def test_without_the_full_history_changes_are_unknown(tmp_path):
    assert market.changed_since(tmp_path, ("a.py",), FRESH) is None


def test_the_real_file_is_valid_and_prints(capsys):
    assert market.main([str(MATRIX), "--today", "2026-12-28"]) == 0
    out = capsys.readouterr().out
    assert "輸" in out
    assert "ChatGPT" in out


def test_strict_fails_until_the_claim_is_proven():
    assert market.main([str(MATRIX), "--today", "2026-12-28", "--strict"]) == 1


def test_a_broken_file_ends_with_2(tmp_path, capsys):
    assert market.main([str(write(tmp_path, "x = ["))]) == 2
    assert market.main([str(tmp_path / "none.toml")]) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_the_numbers_in_the_proof():
    text = (ROOT / "docs" / "proofs" / "market-scoreboard.md").read_text(encoding="utf-8")
    matrix = load(MATRIX, ROOT)
    quality = [item for item in matrix.items if item.quality]
    pairs = 29
    answers = len(quality) * pairs * (1 + len(matrix.others))
    for claim in (
        f"K = {len(matrix.items)}、P = {len(matrix.others)}",
        f"共 {len(matrix.items) * len(matrix.others)} 格",
        f"58 × 0.3 = {2 * pairs * 0.3:.1f}%",
        f"58 × 1.1 = {2 * pairs * 1.1:.1f}%",
        f"= **{100 - 20 - 11}%**",
        f"{len(quality)} × 29 × (1 + 4) = {answers} 個回答",
        f"要 {answers // 15} 週",
    ):
        assert claim in text
