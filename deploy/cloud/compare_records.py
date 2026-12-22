"""After a restore: list where the replaced record and the restored one disagree.

    python compare_records.py <replaced data folder> <restored data folder>

Work done after the backup was made is missing from the restored record, and work that was
pending then may be finished by now. Either could be done again, so this prints every task
and commitment that differs for a person to settle.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.work import WorkStore

Record = dict[str, tuple[str, str]]  # id -> (what it is, its state)


def tasks(data: Path) -> Record:
    found = WorkStore(data / "secretary" / "work.sqlite3").all()
    return {tid: (task.goal, task.state) for tid, task in found.items()}


def commitments(data: Path) -> Record:
    found = CommitmentStore(data / "secretary" / "commitments.jsonl").all()
    return {cid: (item.text, item.status) for cid, item in found.items()}


def differences(kind: str, old: Record, new: Record) -> list[str]:
    lines = []
    for key in sorted(old.keys() | new.keys()):
        was, now = old.get(key), new.get(key)
        if was == now:
            continue
        if was and now and was[0] == now[0]:
            lines.append(f"{kind} {key} {was[0]}：原本 {was[1]}，還原後 {now[1]}")
            continue
        # One id can name two different things: ids are handed out per record.
        if was:
            lines.append(f"{kind} {key} {was[0]}：原本 {was[1]}，還原後沒有這件")
        if now:
            lines.append(f"{kind} {key} {now[0]}：原本沒有這件，還原後 {now[1]}")
    return lines


def main(argv: list[str]) -> int:
    old, new = Path(argv[0]), Path(argv[1])
    if not (old / "secretary").is_dir():
        print("這台主機沒有舊的紀錄可以比對。下面是還原回來的全部，請對照手機推播和聊天")
    lines = differences("工作", tasks(old), tasks(new))
    lines += differences("承諾", commitments(old), commitments(new))
    print("\n".join(lines) or "沒有差別")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
