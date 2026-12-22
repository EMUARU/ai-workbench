"""C2, long-term fit: 4 weeks against the 4 before (ADR 0021).

Expected values come from docs/acceptance/chat-and-research-quality.md, row C2: alert when
voluntary chats fall by half or more, or corrections per chat rise by 50% or more.
"""

from datetime import date

import pytest

from ai_workbench.evals.trend import compare, main, read_weeks

TODAY = date(2026, 12, 23)  # Wednesday of 2026-W52
WEEKS = [f"2026-W{n}" for n in range(44, 52)]
HEAD = "week,voluntary_chats,chats,corrections\n"


def _write(tmp_path, rows, head=HEAD):
    path = tmp_path / "weeks.csv"
    path.write_text(head + "".join(f"{r}\n" for r in rows), encoding="utf-8")
    return path


def _eight(before, after):
    return [f"{w},{','.join(map(str, before if k < 4 else after))}" for k, w in enumerate(WEEKS)]


def _alerts(tmp_path, before, after):
    return compare(read_weeks(_write(tmp_path, _eight(before, after)), TODAY)).alerts


def test_a_steady_month_has_no_alert_and_shows_both_means(tmp_path, capsys):
    path = _write(tmp_path, _eight((10, 12, 3), (9, 12, 3)))
    assert main([str(path)], TODAY) == 0
    out = capsys.readouterr().out
    assert "10.0 → 9.0" in out and "0.25 → 0.25" in out


@pytest.mark.parametrize(("after", "alert"), [(6, False), (5, True), (0, True)])
def test_voluntary_chats_down_by_half_alert(tmp_path, after, alert):
    assert bool(_alerts(tmp_path, (10, 10, 2), (after, 10, 2))) is alert


@pytest.mark.parametrize(("after", "alert"), [(2, False), (3, True), (4, True)])
def test_corrections_per_chat_up_by_half_alert(tmp_path, after, alert):
    assert bool(_alerts(tmp_path, (10, 10, 2), (10, 10, after))) is alert


def test_the_rate_counts_chats_not_weeks(tmp_path):
    # twice the chats with twice the corrections is the same rate
    assert _alerts(tmp_path, (10, 10, 2), (20, 20, 4)) == []


def test_corrections_after_a_month_without_any_alert(tmp_path):
    assert _alerts(tmp_path, (10, 10, 0), (10, 10, 1))
    assert _alerts(tmp_path, (10, 10, 0), (10, 10, 0)) == []


def test_without_chats_the_rate_is_unknown_not_zero(tmp_path, capsys):
    path = _write(tmp_path, _eight((0, 0, 0), (3, 3, 3)))
    assert main([str(path)], TODAY) == 0
    assert "不明" in capsys.readouterr().out


def test_an_alert_ends_with_1(tmp_path, capsys):
    assert main([str(_write(tmp_path, _eight((10, 10, 2), (5, 10, 2))))], TODAY) == 1
    assert "提醒" in capsys.readouterr().out


def test_the_week_that_is_not_over_does_not_count(tmp_path):
    rows = [*_eight((10, 10, 2), (10, 10, 2)), "2026-W52,0,0,0"]
    assert [w.week for w in read_weeks(_write(tmp_path, rows), TODAY)] == WEEKS
    assert len(read_weeks(_write(tmp_path, rows), date(2026, 12, 28))) == 9  # the Monday after


def test_only_the_last_eight_weeks_count_across_a_new_year(tmp_path):
    names = ["2026-W01", *(f"2026-W{n}" for n in range(47, 54)), "2027-W01"]  # 2026 has W53
    rows = [f"{w},{9 if k == 0 else 1},9,0" for k, w in enumerate(names)]
    result = compare(read_weeks(_write(tmp_path, rows), date(2027, 1, 20)))
    assert result.enough and result.alerts == []


@pytest.mark.parametrize("missing", [0, 3, 6])
def test_a_missing_week_is_not_taken_for_zero(tmp_path, capsys, missing):
    rows = _eight((10, 10, 2), (5, 10, 2))
    del rows[missing]
    assert main([str(_write(tmp_path, rows))], TODAY) == 0
    out = capsys.readouterr().out
    assert "還不能比" in out and "提醒" not in out


@pytest.mark.parametrize(
    "row",
    [
        "2026-W51,1,2",
        "2026-W51,1,2,3,4",
        "2026-W51,-1,2,0",
        "2026-W51,3,2,0",  # more voluntary chats than chats
        "2026-W51,1,x,0",
        "2026-W51,1,1.5,0",
        "2025-W53,1,2,0",  # 2025 has no week 53
        "2026-51,1,2,0",
    ],
)
def test_a_wrong_row_is_reported_with_its_line(tmp_path, capsys, row):
    assert main([str(_write(tmp_path, ["2026-W50,1,2,0", row]))], TODAY) == 2
    assert "第 3 行" in capsys.readouterr().err


def test_a_repeated_week_a_wrong_header_or_no_file_is_an_error(tmp_path, capsys):
    assert main([str(_write(tmp_path, ["2026-W50,1,2,0"] * 2))], TODAY) == 2
    assert main([str(_write(tmp_path, [], "week,chats\n"))], TODAY) == 2
    assert main([str(tmp_path / "none.csv")], TODAY) == 2
