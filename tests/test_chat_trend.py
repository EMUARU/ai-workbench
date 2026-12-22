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
    return compare(read_weeks(_write(tmp_path, _eight(before, after)), TODAY), TODAY).alerts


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
    result = compare(read_weeks(_write(tmp_path, rows), date(2027, 1, 13)), date(2027, 1, 13))
    assert result.enough and result.alerts == []


def test_a_busy_week_weighs_more_than_a_quiet_one(tmp_path):
    before = [(5, 10, 2)] * 4
    # 5 corrections in 31 chats is 0.16; the mean of the weekly rates would be 0.55
    after = [(5, 1, 1), (5, 1, 1), (5, 10, 1), (5, 19, 2)]
    rows = [f"{w},{min(v, c)},{c},{x}" for w, (v, c, x) in zip(WEEKS, before + after, strict=True)]
    alerts = compare(read_weeks(_write(tmp_path, rows), TODAY), TODAY).alerts
    assert not any("更正率" in a for a in alerts)


def test_old_data_does_not_alert(tmp_path, capsys):
    rows = [f"2026-W{n},{10 if n < 27 else 1},10,0" for n in range(23, 31)]
    assert main([str(_write(tmp_path, rows))], TODAY) == 0
    out = capsys.readouterr().out
    assert "還不能比" in out and "2026-W51" in out and "提醒" not in out


@pytest.mark.parametrize("missing", [1, 4, 7])  # nine weeks, so eight are left
def test_a_missing_week_is_not_taken_for_zero(tmp_path, capsys, missing):
    rows = ["2026-W43,10,10,2", *_eight((10, 10, 2), (5, 10, 2))]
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
        "2026-W51,0,0,5",  # corrections without a chat
        '2026-W51,1,2,"0',  # a quote that never closes
    ],
)
def test_a_wrong_row_is_reported_with_its_line(tmp_path, capsys, row):
    assert main([str(_write(tmp_path, ["2026-W50,1,2,0", row]))], TODAY) == 2
    assert "從第 3 行開始的這一筆" in capsys.readouterr().err


def test_a_week_far_in_the_future_is_not_a_crash(tmp_path):
    assert main([str(_write(tmp_path, ["9999-W52,1,2,0"]))], TODAY) == 0


def test_an_open_quote_is_reported_with_the_start_of_its_row(tmp_path, capsys):
    """The quote swallows the rest of the file; the last line is not the wrong one."""
    good = [f"{w},1,2,0" for w in WEEKS]
    head = '"week,voluntary_chats,chats,corrections\n'
    assert main([str(_write(tmp_path, good, head))], TODAY) == 2
    assert "從第 1 行開始的這一筆" in capsys.readouterr().err
    rows = [good[0], f'"{good[1]}', *good[2:]]
    assert main([str(_write(tmp_path, rows))], TODAY) == 2
    assert "從第 3 行開始的這一筆" in capsys.readouterr().err


def test_an_open_quote_after_a_field_of_two_lines(tmp_path, capsys):
    """The quote opens on line 3, but its row starts on line 2."""
    assert main([str(_write(tmp_path, ['"2026-W44\n",1,2,"0', "2026-W45,1,2,0"]))], TODAY) == 2
    assert "從第 2 行開始的這一筆" in capsys.readouterr().err


def test_an_empty_file_has_its_own_message(tmp_path, capsys):
    assert main([str(_write(tmp_path, [], ""))], TODAY) == 2
    err = capsys.readouterr().err
    assert "檔案是空的，缺少標題行" in err and "第 1 行" not in err


@pytest.mark.parametrize(
    "head", ["\n", "week,chats\n", '"week,voluntary_chats\n', '"week"x,chats\n']
)
def test_a_wrong_header_is_reported_as_line_1(tmp_path, capsys, head):
    assert main([str(_write(tmp_path, [], head))], TODAY) == 2
    assert "從第 1 行開始的這一筆" in capsys.readouterr().err


def test_a_repeated_week_a_wrong_header_or_no_file_is_an_error(tmp_path, capsys):
    assert main([str(_write(tmp_path, ["2026-W50,1,2,0"] * 2))], TODAY) == 2
    assert main([str(_write(tmp_path, [], "week,chats\n"))], TODAY) == 2
    assert main([str(tmp_path / "none.csv")], TODAY) == 2
