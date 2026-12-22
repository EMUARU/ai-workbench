"""After a restore: list what the replaced record knew and the restored one does not.

    python newer_records.py <replaced data folder> <restored data folder>

Work done after the backup was made is missing from the restored record, so the host
could do it again. This prints each such task and commitment for a person to settle.
"""

from __future__ import annotations

import sys
from pathlib import Path

from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.work import WorkStore


def newer(old: Path, new: Path) -> list[str]:
    lines = []
    before = WorkStore(new / "secretary" / "work.sqlite3").all()
    for tid, task in WorkStore(old / "secretary" / "work.sqlite3").all().items():
        kept = before.get(tid)
        if kept is None or (kept.goal, kept.state) != (task.goal, task.state):
            now = kept.state if kept and kept.goal == task.goal else "沒有這件"
            lines.append(f"工作 {tid} {task.goal}：原本 {task.state}，還原後 {now}")
    had = CommitmentStore(new / "secretary" / "commitments.jsonl").all()
    for cid, item in CommitmentStore(old / "secretary" / "commitments.jsonl").all().items():
        kept_item = had.get(cid)
        if kept_item is None or (kept_item.text, kept_item.status) != (item.text, item.status):
            same = kept_item and kept_item.text == item.text
            now = kept_item.status if same else "沒有這件"
            lines.append(f"承諾 {cid} {item.text}：原本 {item.status}，還原後 {now}")
    return lines


def main(argv: list[str]) -> int:
    old, new = Path(argv[0]), Path(argv[1])
    if not (old / "secretary").is_dir():
        print("這台主機沒有舊的紀錄可以比對，請對照手機推播和聊天")
        return 0
    print("\n".join(newer(old, new)) or "沒有差別")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
