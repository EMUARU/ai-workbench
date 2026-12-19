"""Prepared work: the head of staff gets things ready before they are due (ADR 0020).

- A commitment with a due time is prepared starting ``G + prep_hours`` before it is due,
  where ``G`` is the longest gap between two scheduled briefs. Then the result is ready
  before some brief that still comes before the deadline, so the owner hears about it in
  a brief instead of being interrupted (docs/proofs/service-team.md §3).
- A routine (for example the weekly job search) is prepared on its days after its time.
- Preparation makes drafts only. It ends in a decision with at least two options and a
  recommendation, or in ``prep done`` when nothing needs the owner.

Decisions are stored like commitments: append-only JSON lines.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
KEEP_DAYS = 14  # prep records older than this are forgotten
ROUTINE_KEYS = {"id", "title", "days", "at", "instructions"}


def _minutes(hhmm: str) -> int:
    hh, mm = hhmm.split(":")
    return (int(hh) % 24) * 60 + int(mm)


def max_brief_gap_hours(brief_times: list[str]) -> float:
    """Longest wait, in hours, from any moment of the day to the next brief."""
    marks = sorted(_minutes(t) for t in brief_times)
    if not marks:
        raise ValueError("brief_times is empty")
    gaps = [b - a for a, b in zip(marks, marks[1:], strict=False)]
    gaps.append(marks[0] + 24 * 60 - marks[-1])
    return max(gaps) / 60


@dataclass(frozen=True)
class PrepJob:
    key: str  # stable: commit:<id>:<due> or routine:<id>:<local date>
    title: str
    instructions: str
    due: str = ""


def _routines(cfg: SecretaryConfig) -> list[dict]:
    out = []
    for raw in cfg.prep_routines:
        missing = {"id", "title", "days", "at"} - set(raw)
        extra = set(raw) - ROUTINE_KEYS
        days = raw.get("days", [])
        if missing or extra or not days or any(d not in DAYS for d in days):
            raise ValueError(f"prep routine {raw.get('id', '?')}: needs id, title, days, at")
        _minutes(raw["at"])
        out.append(raw)
    return out


def due_jobs(cfg: SecretaryConfig, now: datetime, started: dict[str, str]) -> list[PrepJob]:
    """Jobs that should start now and have not been started yet."""
    tz = ZoneInfo(cfg.timezone)
    lead = timedelta(hours=max_brief_gap_hours(cfg.brief_times) + cfg.prep_hours)
    jobs = []
    for c in CommitmentStore(cfg.commitments_file).open():
        due = c.due_at()
        if due is None or not due - lead <= now < due:
            continue
        key = f"commit:{c.id}:{c.due}"
        if key not in started:
            jobs.append(PrepJob(key, c.text, f"把這件事需要的東西先準備好：{c.text}", c.due))
    local = now.astimezone(tz)
    for r in _routines(cfg):
        if DAYS[local.weekday()] not in r["days"]:
            continue
        if local.hour * 60 + local.minute < _minutes(r["at"]):
            continue
        key = f"routine:{r['id']}:{local.date().isoformat()}"
        if key not in started:
            jobs.append(PrepJob(key, r["title"], r.get("instructions", r["title"])))
    return jobs


def prep_message(job: PrepJob, cmd: str) -> str:
    due = f"期限 {job.due}。" if job.due else ""
    return (
        f"【總管：主動準備】{job.title}。{due}{job.instructions} "
        "用 sessions_spawn 交給背景子代理去做，這一輪不要等，交出去後回覆 NO_REPLY。"
        "規則：只做草稿；不得寄出、投遞、送出表單、合併、push、付款或做任何對外動作，"
        "那些等老闆決定後由老闆或守門程式處理。"
        f'做完時，需要老闆決定就執行 {cmd} decide add --prep {job.key} "<問題>" '
        '--option "<選項1>" --option "<選項2>" --recommend <推薦第幾個>，'
        "問題附上草稿位置與一句理由；不需要老闆決定就執行 "
        f"{cmd} prep done {job.key}。不要另外傳訊息給老闆，決定會放進下一則晨報或晚間收尾。"
    )


@dataclass
class Decision:
    id: str
    question: str
    options: list[str] = field(default_factory=list)
    recommend: int = 1  # 1-based
    prep_key: str = ""
    created: str = ""
    status: str = "open"  # open, answered, dropped
    answer: int = 0


class DecisionStore:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def _append(self, event: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(event, ensure_ascii=False) + "\n")

    def all(self) -> dict[str, Decision]:
        items: dict[str, Decision] = {}
        if not self.path.exists():
            return items
        for line in self.path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ev = json.loads(line)
            if ev.get("op") == "add":
                fields = {k: v for k, v in ev.items() if k in Decision.__dataclass_fields__}
                items[ev["id"]] = Decision(**fields)
            elif ev.get("id") in items and ev.get("op") == "answer":
                d = items[ev["id"]]
                d.status, d.answer = "answered", int(ev["answer"])
            elif ev.get("id") in items and ev.get("op") == "drop":
                items[ev["id"]].status = "dropped"
        return items

    def open(self) -> list[Decision]:
        return [d for d in self.all().values() if d.status == "open"]

    def add(
        self, question: str, options: list[str], recommend: int, now: datetime, prep_key: str = ""
    ) -> Decision:
        options = [o.strip() for o in options if o.strip()]
        if not question.strip() or len(options) < 2:
            raise ValueError("一個決定要有問題和至少兩個選項")
        if not 1 <= recommend <= len(options):
            raise ValueError(f"推薦要是 1 到 {len(options)} 之間")
        base = now.strftime("D%m%d")
        n = 1 + sum(1 for k in self.all() if k.startswith(base))
        d = Decision(
            f"{base}-{n}",
            question.strip(),
            options,
            recommend,
            prep_key,
            now.isoformat(timespec="minutes"),
        )
        self._append({"op": "add", **asdict(d)})
        return d

    def answer(self, did: str, choice: int, now: datetime) -> Decision:
        d = self.all().get(did)
        if d is None or d.status != "open":
            raise KeyError(f"沒有待決定的 {did}")
        if not 1 <= choice <= len(d.options):
            raise ValueError(f"選項要是 1 到 {len(d.options)} 之間")
        self._append({"op": "answer", "id": did, "answer": choice, "at": now.isoformat()})
        return self.all()[did]

    def drop(self, did: str) -> None:
        if did not in self.all():
            raise KeyError(f"沒有這個決定：{did}")
        self._append({"op": "drop", "id": did})


class PrepState:
    """Which preparations were started and which reported back (decision or done)."""

    def __init__(self, cfg: SecretaryConfig) -> None:
        self.path = Path(cfg.state_dir) / "prep.json"

    def load(self) -> dict[str, dict[str, str]]:
        if not self.path.exists():
            return {"started": {}, "done": {}}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return {"started": data.get("started", {}), "done": data.get("done", {})}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def mark_started(self, key: str, now: datetime) -> None:
        data = self.load()
        cutoff = now - timedelta(days=KEEP_DAYS)
        for part in ("started", "done"):
            data[part] = {
                k: at for k, at in data[part].items() if datetime.fromisoformat(at) >= cutoff
            }
        data["started"][key] = now.isoformat(timespec="seconds")
        self._save(data)

    def mark_done(self, key: str, now: datetime) -> None:
        data = self.load()
        data["done"][key] = now.isoformat(timespec="seconds")
        self._save(data)

    def silent(self, cfg: SecretaryConfig, now: datetime) -> list[tuple[str, str]]:
        """(key, started) of preparations past prep_hours with no decision and no done."""
        data = self.load()
        decided = {d.prep_key for d in DecisionStore(cfg.decisions_file).all().values()}
        limit = timedelta(hours=cfg.prep_hours)
        return [
            (key, at)
            for key, at in data["started"].items()
            if key not in data["done"]
            and key not in decided
            and now - datetime.fromisoformat(at) > limit
        ]
