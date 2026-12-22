"""One phone push per check-in or brief, even when a process dies half-way (#58).

Order: save the result -> push -> mark the items as told once ntfy accepted the push.
Each step is written to ``state.json`` before the next one starts, so whoever runs next
(the watcher, or the agent's ``reply``) continues from there:

- result saved, no push begun: push it;
- push begun, outcome unknown (killed, or the connection broke): ask ntfy whether it has
  a message with this batch's sequence id. Yes: done. No: push again.

A push that is repeated anyway carries the same sequence id, so the phone replaces the
notification instead of adding one. What this does and does not guarantee:
docs/proofs/outbox.md.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from ai_workbench.doctor.system import System
from ai_workbench.secretary import push
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.engine import Secretary, State
from ai_workbench.secretary.prep import locked

# ntfy shows a message to pollers some seconds after accepting it, and a request we lost
# sight of may still be on its way: "not there" counts only after this long.
SETTLE = timedelta(minutes=2)
# How long one attempt can take when nobody saw it end (the process was killed).
ATTEMPT = timedelta(seconds=30)
# ntfy cannot be asked: push again after this long (a replaced push beats a lost one).
ASK_FOR = timedelta(hours=1)
NOT_READY = "還在整理。打開後可以問「剛剛有什麼事」"
MAX_RESULT = 20_000  # characters kept of one reply


def state_path(cfg: SecretaryConfig) -> Path:
    return Path(cfg.state_dir) / "state.json"


def _load(cfg: SecretaryConfig) -> State:
    # Under the lock too: Windows cannot replace a file that somebody has open.
    path = state_path(cfg)
    with locked(path):
        return State.load(path)


def _edit(cfg: SecretaryConfig, change):
    """Run ``change(secretary)`` on the saved state under its lock, then save."""
    path = state_path(cfg)
    with locked(path):
        sec = Secretary(cfg, State.load(path))
        out = change(sec)
        sec.state.save(path)
    return out


def reply(cfg: SecretaryConfig, system: System, batch: str, text: str = "") -> str:
    """The agent's reply for ``batch`` is ready: save it, then push. Safe to repeat."""
    now = system.now()
    found = _edit(cfg, lambda sec: sec.save_result(batch, text.strip()[:MAX_RESULT], now))
    if found == "unknown":
        return f"找不到批次 {batch}（可能已過期）"
    if found == "sent":
        return "已存好；這一則先前已經推播過，不會再推"
    if found == "told":
        return "已存好，並記錄為已告知"
    if batch in flush(cfg, system):
        return "已存好並推播，記錄為已告知"
    return "已存好；推播還沒成功，背景會再送，不用重做"


def flush(cfg: SecretaryConfig, system: System) -> list[str]:
    """Push everything that is due. Returns the batches ntfy accepted."""
    if not push.enabled(cfg):
        return []
    if not _load(cfg).pending:
        return []
    done = []
    try:
        # One pusher at a time. The system frees this lock when its holder dies.
        with locked(state_path(cfg).with_name("push")):
            for batch in Secretary(cfg, _load(cfg)).due(system.now()):
                if _push_one(cfg, system, batch):
                    done.append(batch)
    except TimeoutError:
        pass  # another process is pushing; the watcher looks again soon
    return done


def _push_one(cfg: SecretaryConfig, system: System, batch: str) -> bool:
    # Looked up again for each one: the pushes before it took time, and quiet hours may
    # have begun.
    state = _load(cfg)
    info = state.pending.get(batch)
    if info is None or batch not in Secretary(cfg, state).due(system.now()):
        return False
    if info.get("push_at"):  # an earlier attempt ended without an answer
        began = datetime.fromisoformat(info["push_at"])
        ended = datetime.fromisoformat(info["push_end"]) if "push_end" in info else began + ATTEMPT
        waited = system.now() - ended
        there = push.has(cfg, batch, datetime.fromisoformat(info["push_first"]))
        if there:
            return _edit(cfg, lambda sec: sec.pushed(batch, system.now()))
        if waited < (ASK_FOR if there is None else SETTLE):
            return False
    if not _edit(cfg, lambda sec: sec.push_begins(batch, system.now())):
        return False
    body = "" if info.get("result_at") else NOT_READY
    answer = push.attempt(cfg, info["title"], info["priority"], body, batch)
    if answer == push.ACCEPTED:
        return _edit(cfg, lambda sec: sec.pushed(batch, system.now()))
    if answer == push.REFUSED:
        _edit(cfg, lambda sec: sec.push_refused(batch, system.now()))
    else:
        _edit(cfg, lambda sec: sec.push_unanswered(batch, system.now()))
    return False


def _stage(info: dict) -> str:
    if info.get("accepted_at"):
        return "ntfy 已接受推播"
    if info.get("push_at"):
        return "推播送出過，還不確定有沒有收到"
    if info.get("result_at"):
        return "結果已存，等推播"
    return "已交辦，等代理寫好"


def show(cfg: SecretaryConfig, last: int) -> str:
    """Recent batches, last rung first: how far each one got, and what it said."""
    state = _load(cfg)
    # What rang last comes first: that is what the owner is asking about.
    rows = sorted(
        (state.sent | state.pending).items(),
        key=lambda kv: kv[1].get("accepted_at") or kv[1].get("push_at") or kv[1]["at"],
        reverse=True,
    )
    out = []
    for batch, info in rows[:last]:
        out.append(f"## {batch}：{_stage(info)}")
        for key, label in (
            ("at", "交辦"),
            ("result_at", "結果存好"),
            ("push_at", "推播送出"),
            ("accepted_at", "推播被接受"),
        ):
            out.append(f"- {label}：{info.get(key) or '還沒有'}")
        out.append("- 有沒有打開：不知道（ntfy 不回報）")
        out += ["", info.get("result") or info.get("material") or "（沒有內容）", ""]
    return "\n".join(out) or "（最近沒有通知）"
