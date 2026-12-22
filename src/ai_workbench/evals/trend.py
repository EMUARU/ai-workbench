"""C2, long-term fit of the assistant's personality: the last 4 weeks against the 4 before.

Input: a CSV with one row per finished ISO week, kept in the private repository:

    week,voluntary_chats,chats,corrections
    2026-W51,9,12,3

``python -m ai_workbench.evals.trend weeks.csv`` ends with 0 (no alert, or too few weeks to
compare), 1 (alert) or 2 (the file is wrong). An alert says "look into it", not "it got
worse": a few weeks show only large changes (ADR 0021). Counting the chats and corrections
from the logs is not done here.
"""

from __future__ import annotations

import csv
import re
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

WINDOW = 4  # weeks
COLUMNS = ["week", "voluntary_chats", "chats", "corrections"]
_WEEK = re.compile(r"(\d{4})-W(\d{2})", re.ASCII)
_COUNT = re.compile(r"\d{1,6}", re.ASCII)


@dataclass(frozen=True)
class Week:
    monday: date
    week: str
    voluntary: int
    chats: int
    corrections: int


@dataclass
class Trend:
    enough: bool = False
    lines: list[str] = field(default_factory=list)
    alerts: list[str] = field(default_factory=list)


def _row(cells: list[str]) -> Week:
    if len(cells) != len(COLUMNS):
        raise ValueError(f"要有 {len(COLUMNS)} 欄")
    name, *counts = (c.strip() for c in cells)
    match = _WEEK.fullmatch(name)
    if not match:
        raise ValueError("週要寫成 2026-W51")
    try:
        monday = date.fromisocalendar(int(match[1]), int(match[2]), 1)
    except ValueError:
        raise ValueError("沒有這一週") from None
    if not all(_COUNT.fullmatch(c) for c in counts):
        raise ValueError("次數要是 0 以上的整數")
    voluntary, chats, corrections = map(int, counts)
    if voluntary > chats:
        raise ValueError("主動聊天次數不能多過聊天次數")
    if corrections and not chats:
        raise ValueError("沒有聊天，不會有更正")
    return Week(monday, name, voluntary, chats, corrections)


def read_weeks(path: Path, today: date) -> list[Week]:
    """The finished weeks, oldest first. Raises ValueError naming the wrong line."""
    weeks: dict[date, Week] = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file, strict=True)
        line = 1  # where the current row starts: an open quote runs on to the end
        try:
            head = next(rows, None)
            if head is not None and [c.strip() for c in head] != COLUMNS:
                raise ValueError(f"標題要是 {','.join(COLUMNS)}")
            while True:
                line = rows.line_num + 1
                cells = next(rows, None)
                if cells is None:
                    break
                if not cells:
                    continue
                week = _row(cells)
                if week.monday in weeks:
                    raise ValueError("這一週寫了兩次")
                weeks[week.monday] = week
        except csv.Error:
            raise ValueError(f"從第 {line} 行開始的這一筆：引號或格式不對") from None
        except ValueError as error:
            raise ValueError(f"從第 {line} 行開始的這一筆：{error}") from None
    if head is None:
        raise ValueError("檔案是空的，缺少標題行")
    return [w for day, w in sorted(weeks.items()) if day <= _last_finished(today)]


def _last_finished(today: date) -> date:
    """The Monday of the last week that is over."""
    return today - timedelta(days=today.weekday() + 7)


def _rate(corrections: int, chats: int) -> str:
    return f"{corrections / chats:.2f}" if chats else "不明"


def compare(weeks: list[Week], today: date) -> Trend:
    """Compare the last 4 weeks with the 4 before. A missing week is not a zero, and old
    data says nothing about now."""
    end = _last_finished(today)
    last = weeks[-2 * WINDOW :]
    wanted = [end - timedelta(weeks=k) for k in reversed(range(2 * WINDOW))]
    if [w.monday for w in last] != wanted:
        year, week, _ = end.isocalendar()
        why = f"要有到 {year}-W{week:02} 為止連續 {2 * WINDOW} 個完整的週，中間不能缺"
        return Trend(lines=[f"還不能比：{why}"])
    old, new = last[:WINDOW], last[WINDOW:]
    voluntary = [sum(w.voluntary for w in part) for part in (old, new)]
    chats = [sum(w.chats for w in part) for part in (old, new)]
    # Per chat over the whole window, so a week with one chat does not weigh as much as
    # a week with twenty.
    corrections = [sum(w.corrections for w in part) for part in (old, new)]
    out = Trend(enough=True)
    out.lines = [
        f"{old[0].week}–{old[-1].week} → {new[0].week}–{new[-1].week}（每 {WINDOW} 週平均）",
        f"每週主動聊天：{voluntary[0] / WINDOW:.1f} → {voluntary[1] / WINDOW:.1f}",
        f"每次聊天的更正：{_rate(corrections[0], chats[0])} → {_rate(corrections[1], chats[1])}",
    ]
    # Whole numbers, so exactly half and exactly 50% more are not lost to rounding.
    if voluntary[0] and 2 * voluntary[1] <= voluntary[0]:
        out.alerts.append("主動聊天次數掉了一半以上")
    rose = 2 * corrections[1] * chats[0] >= 3 * corrections[0] * chats[1]
    if all(chats) and corrections[1] and rose:
        out.alerts.append("更正率高了 50% 以上")
    return out


def main(argv: list[str] | None = None, today: date | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp932 etc.
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("用法：python -m ai_workbench.evals.trend <每週次數.csv>", file=sys.stderr)
        return 2
    try:
        today = today or date.today()  # this computer's own date
        trend = compare(read_weeks(Path(args[0]), today), today)
    except OSError as error:
        print(f"讀不到檔案（{type(error).__name__}）", file=sys.stderr)
        return 2
    except (ValueError, csv.Error) as error:
        print(f"檔案內容不對：{error}", file=sys.stderr)
        return 2
    print("\n".join(trend.lines))
    for alert in trend.alerts:
        print(f"提醒：{alert}，查一下是不是換了模型、人設或記憶")
    return 1 if trend.alerts else 0


if __name__ == "__main__":
    sys.exit(main())
