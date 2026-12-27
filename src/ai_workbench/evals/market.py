"""Do we beat the products people can buy? A scoreboard that never says more than it knows.

    python -m ai_workbench.evals.market evals/market/matrix.toml [--strict]

The file lists what a person can do, and for us and every other product whether it can be
done, with a source and the day somebody looked. "Better at it" is only ever decided by
counted trials. Nothing here calls a model. Ends with 0 (the file is right), 1 (``--strict``
and "we beat them all" is not proven) or 2 (the file is wrong). Why the rules are what they
are: docs/proofs/market-scoreboard.md, ADR 0035.
"""

from __future__ import annotations

import argparse
import datetime as dt
import math
import subprocess
import sys
import tomllib
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from ai_workbench.evals.bounds import zero_failure_upper_bound
from ai_workbench.evals.task import HTTPS_URL

STATES = ("yes", "partial", "no", "not_found", "unknown")
RANK = {"yes": 2, "partial": 1, "no": 0}
OUR_BASES = ("live", "built", "doc")
THEIR_BASES = ("official", "press")
MAX_AGE_DAYS = 31  # these products change every week
ALPHA = 0.05
NOT_WORSE_RATE = 0.10  # "as good": they do better in at most one case out of ten

VERDICTS = {
    "win": "贏",
    "likely": "可能贏",
    "tie": "平手",
    "loss": "輸",
    "unknown": "不知道",
}


@dataclass(frozen=True)
class Cell:
    state: str
    basis: str = ""
    source: str = ""
    checked_on: dt.date | None = None
    note: str = ""


@dataclass(frozen=True)
class Trials:
    """The same tasks given to us and to one other product, judged without the names."""

    product: str
    wins: int
    losses: int
    ties: int
    source: str
    checked_on: dt.date
    stand_in: bool = False  # the vendor's command line was used, not the app people buy


@dataclass(frozen=True)
class Item:
    id: str
    group: str
    what: str
    next: str = ""
    paths: tuple[str, ...] = ()
    cells: dict[str, Cell] = field(default_factory=dict)  # empty for quality
    trials: dict[str, Trials] = field(default_factory=dict)
    quality: bool = False


@dataclass(frozen=True)
class Matrix:
    products: dict[str, str]  # "ours" first
    items: list[Item]

    @property
    def others(self) -> list[str]:
        return [p for p in self.products if p != "ours"]


@dataclass(frozen=True)
class Report:
    verdicts: dict[tuple[str, str], str]  # (item, product) -> verdict
    proven: bool


def _old(day: dt.date | None, today: dt.date) -> bool:
    # A date in the future is a typo that would never expire. One day of slack: the owner's
    # calendar runs ahead of UTC.
    return day is None or not -1 <= (today - day).days <= MAX_AGE_DAYS


def compare(ours: Cell, theirs: Cell, today: dt.date, changed: bool = False) -> str:
    """Can it be done: us against one other product. Age and changes can only cost us."""
    if ours.state in RANK and theirs.state in RANK and RANK[ours.state] < RANK[theirs.state]:
        return "loss"
    if ours.state not in ("yes", "partial") or ours.basis != "live":
        return "unknown"
    if changed or _old(ours.checked_on, today) or _old(theirs.checked_on, today):
        return "unknown"
    if theirs.state == "not_found":
        return "likely"
    if theirs.state not in RANK:
        return "unknown"
    if RANK[ours.state] == RANK[theirs.state]:
        return "tie"
    return "win" if theirs.basis == "official" else "likely"


def sign_test(better: int, worse: int) -> float:
    """Chance of at least ``better`` out of all decided pairs if neither side is better."""
    n = better + worse
    return sum(math.comb(n, k) for k in range(better, n + 1)) / 2**n


def judge_trials(trials: Trials | None, today: dt.date, changed: bool = False) -> str:
    """Who does it better, from pairs of the same task."""
    if trials is None:
        return "unknown"
    decided = trials.wins + trials.losses
    if decided and sign_test(trials.losses, trials.wins) <= ALPHA:
        return "loss"
    if changed or trials.stand_in or _old(trials.checked_on, today):
        return "unknown"
    if decided and sign_test(trials.wins, trials.losses) <= ALPHA:
        return "win"
    pairs = decided + trials.ties
    if pairs and not trials.losses and zero_failure_upper_bound(pairs) <= NOT_WORSE_RATE:
        return "tie"
    return "unknown"


def report(matrix: Matrix, today: dt.date, changed: dict[str, bool]) -> Report:
    verdicts = {}
    for item in matrix.items:
        for product in matrix.others:
            moved = changed.get(item.id, False)
            if item.quality:
                verdict = judge_trials(item.trials.get(product), today, moved)
            else:
                verdict = compare(item.cells["ours"], item.cells[product], today, moved)
            verdicts[item.id, product] = verdict
    # Better than every product: never behind, nothing open, and ahead of each at least once.
    # That once is something they cannot do: with several trials, one win can be luck.
    features = [item.id for item in matrix.items if not item.quality]
    proven = all(v in ("win", "tie") for v in verdicts.values()) and all(
        any(verdicts[name, p] == "win" for name in features) for p in matrix.others
    )
    return Report(verdicts, proven)


# --- the file -----------------------------------------------------------------------------


def _text(value: object, where: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where} must be a non-empty string")
    if "|" in value or "\n" in value:  # it would write a cell of its own on the page
        raise ValueError(f"{where} must be one line without |")
    return value


def _date(value: object, where: str) -> dt.date:
    if not isinstance(value, dt.date) or isinstance(value, dt.datetime):
        raise ValueError(f"{where} must be a date such as 2026-12-27")
    return value


def _keys(data: object, allowed: set[str], where: str) -> dict:
    if not isinstance(data, dict):
        raise ValueError(f"{where} must be a table")
    if extra := set(data) - allowed:
        raise ValueError(f"{where}: unknown key {', '.join(sorted(extra))}")
    return data


def _inside(root: Path, name: str, where: str) -> str:
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()) or not path.exists():
        raise ValueError(f"{where}: {name} is not in this repository")
    return name


def _cell(data: object, product: str, where: str, root: Path) -> Cell:
    data = _keys(data, {"state", "basis", "source", "checked_on", "note"}, where)
    state = data.get("state")
    if state not in STATES:
        raise ValueError(f"{where}: state must be one of {STATES}")
    note = _text(data.get("note", "-"), f"{where}: note")
    if state == "unknown":
        return Cell(state, note=note)
    bases = OUR_BASES if product == "ours" else THEIR_BASES
    if data.get("basis") not in bases:
        raise ValueError(f"{where}: basis must be one of {bases}")
    source = _text(data.get("source"), f"{where}: source")
    if product == "ours":
        _inside(root, source, f"{where}: source")
    elif not HTTPS_URL.fullmatch(source):
        raise ValueError(f"{where}: source must be a full https:// address")
    day = _date(data.get("checked_on"), f"{where}: checked_on")
    return Cell(state, data["basis"], source, day, note)


def _trials(data: object, others: list[str], where: str) -> Trials:
    names = ("product", "wins", "losses", "ties", "source", "checked_on", "stand_in")
    data = _keys(data, set(names), where)
    if data.get("product") not in others:
        raise ValueError(f"{where}: product must be one of {others}")
    counts = [data.get(n) for n in ("wins", "losses", "ties")]
    if any(type(c) is not int or c < 0 for c in counts):
        raise ValueError(f"{where}: wins, losses and ties must be whole numbers >= 0")
    stand_in = data.get("stand_in", False)
    if not isinstance(stand_in, bool):
        raise ValueError(f"{where}: stand_in must be true or false")
    source = _text(data.get("source"), f"{where}: source")
    if not HTTPS_URL.fullmatch(source):
        raise ValueError(f"{where}: source must be a full https:// address")
    day = _date(data.get("checked_on"), f"{where}: checked_on")
    return Trials(data["product"], *counts, source, day, stand_in)


def _item(data: object, products: dict[str, str], where: str, root: Path) -> Item:
    fixed = {"id", "group", "what", "next", "paths", "kind", "trials"}
    data = _keys(data, fixed | set(products), where)
    where = _text(data.get("id"), f"{where}: id")
    group = _text(data.get("group"), f"{where}: group")
    what = _text(data.get("what"), f"{where}: what")
    then = _text(data.get("next", "-"), f"{where}: next")
    paths = data.get("paths", [])
    if not isinstance(paths, list):
        raise ValueError(f"{where}: paths must be a list")
    paths = tuple(_inside(root, _text(p, f"{where}: paths"), f"{where}: paths") for p in paths)
    kind = data.get("kind", "feature")
    if kind not in ("feature", "quality"):
        raise ValueError(f"{where}: kind must be feature or quality")
    if kind == "quality":
        if any(p in data for p in products):
            raise ValueError(f"{where}: a quality item has trials, not a state per product")
        others = [p for p in products if p != "ours"]
        rows = data.get("trials", [])
        if not isinstance(rows, list):
            raise ValueError(f"{where}: trials must be written as [[items.trials]]")
        trials = [_trials(t, others, f"{where}: trials {n}") for n, t in enumerate(rows, 1)]
        by_product = {t.product: t for t in trials}
        if len(by_product) != len(trials):
            raise ValueError(f"{where}: one set of trials per product; add them up")
        return Item(where, group, what, then, paths, trials=by_product, quality=True)
    if "trials" in data:
        raise ValueError(f"{where}: trials belong to a quality item")
    if missing := [p for p in products if p not in data]:
        raise ValueError(f"{where}: nothing about {', '.join(missing)}")
    cells = {p: _cell(data[p], p, f"{where}: {p}", root) for p in products}
    ours = cells["ours"]
    if ours.basis == "live" and ours.state in ("yes", "partial") and not paths:
        raise ValueError(f"{where}: paths must name our code behind what is live")
    return Item(where, group, what, then, paths, cells)


def load(path: Path, root: Path) -> Matrix:
    """Read and check the file. Every mistake is a ValueError that names the place."""
    with path.open("rb") as file:
        data = _keys(tomllib.load(file), {"products", "items"}, path.name)
    products = data.get("products")
    if not isinstance(products, dict) or "ours" not in products or len(products) < 2:
        raise ValueError("products must name ours and at least one other")
    for key, name in products.items():
        _text(name, f"products: {key}")
    rows = data.get("items")
    if not isinstance(rows, list) or not rows:
        raise ValueError("items must be written as [[items]], at least one")
    items = [_item(row, products, f"item {n}", root) for n, row in enumerate(rows, 1)]
    for name, count in Counter(item.id for item in items).items():
        if count > 1:
            raise ValueError(f"id {name} is used twice")
    return Matrix(products, items)


def _git(root: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(  # noqa: S603 - fixed program, no shell
            ["git", "-C", str(root), *args],  # noqa: S607
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def changed_since(root: Path, paths: tuple[str, ...], day: dt.date) -> bool | None:
    """Did this code change on ``day`` or later? None: git or the full history is not here.

    The same day counts, because a date does not say which came first. A merge counts on the
    day it was merged, not on the day the branch was written.
    """
    if _git(root, "rev-parse", "--is-shallow-repository") != "false":
        return None
    if _git(root, "status", "--porcelain", "--", *paths) != "":
        return True
    last = _git(root, "log", "-1", "--first-parent", "-m", "--format=%ct", "--", *paths)
    if not last:
        return None
    return dt.datetime.fromtimestamp(int(last.split()[0]), dt.UTC).date() >= day


# --- the page -----------------------------------------------------------------------------


def render(matrix: Matrix, result: Report, today: dt.date, moved: dict[str, bool]) -> str:
    others = matrix.others
    total = Counter(result.verdicts.values())
    claim = "已證明" if result.proven else "還不能說"
    out = [
        f"# 和市面產品比（{today}）",
        "",
        f"**「超越所有市面產品」：{claim}。** "
        + "、".join(f"{word} {total[key]}" for key, word in VERDICTS.items())
        + f"（{len(matrix.items)} 項 × {len(others)} 家）",
        "",
        "| 對手 | " + " | ".join(VERDICTS.values()) + " |",
        "| --- |" + " --- |" * len(VERDICTS),
    ]
    for product in others:
        count = Counter(result.verdicts[item.id, product] for item in matrix.items)
        cells = " | ".join(str(count[key]) for key in VERDICTS)
        out.append(f"| {matrix.products[product]} | {cells} |")
    names = " | ".join(matrix.products[p] for p in others)
    out += ["", f"| | 項目 | {names} |", "| --- | --- |" + " --- |" * len(others)]
    for item in matrix.items:
        row = " | ".join(VERDICTS[result.verdicts[item.id, p]] for p in others)
        mark = "（程式改過，要重看）" if moved.get(item.id) else ""
        out.append(f"| {item.group} | {item.what}{mark} | {row} |")
    behind = {
        item.id: [p for p in others if result.verdicts[item.id, p] == "loss"]
        for item in matrix.items
    }
    out += ["", "## 先補哪裡（輸給越多家的越前面）", ""]
    for item in sorted(matrix.items, key=lambda i: -len(behind[i.id])):
        if behind[item.id]:
            who = "、".join(matrix.products[p] for p in behind[item.id])
            out.append(f"- **{item.what}**：輸給 {who}。下一步：{item.next}")
    out += ["", "## 誰做得比較好，還沒比過", ""]
    for item in matrix.items:
        if item.quality and any(result.verdicts[item.id, p] == "unknown" for p in others):
            out.append(f"- **{item.what}**。下一步：{item.next}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")  # Windows consoles default to cp932 etc.
    ap = argparse.ArgumentParser(prog="python -m ai_workbench.evals.market")
    ap.add_argument("file", type=Path)
    ap.add_argument("--strict", action="store_true", help="end with 1 until the claim is proven")
    ap.add_argument("--today", type=dt.date.fromisoformat, default=None, help="for tests")
    args = ap.parse_args(argv)
    today = args.today or dt.datetime.now(dt.UTC).date()
    root = Path(_git(args.file.parent, "rev-parse", "--show-toplevel") or args.file.parent)
    try:
        matrix = load(args.file, root)
    except (OSError, ValueError) as error:  # TOMLDecodeError is a ValueError
        print(f"{args.file.name}: {error}", file=sys.stderr)
        return 2
    moved = {}
    for item in matrix.items:
        days = [c.checked_on for p, c in item.cells.items() if p == "ours" and c.checked_on]
        days += [t.checked_on for t in item.trials.values()]
        if item.quality and days and not item.paths:
            moved[item.id] = True  # nobody said which code the trials were about
        elif item.paths and days:
            # Unknown counts as changed: a win needs somebody to have looked.
            moved[item.id] = changed_since(root, item.paths, min(days)) is not False
    result = report(matrix, today, moved)
    print(render(matrix, result, today, moved), end="")
    return 1 if args.strict and not result.proven else 0


if __name__ == "__main__":
    sys.exit(main())
