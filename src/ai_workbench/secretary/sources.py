"""Collectors: each turns one source into Items. No model calls, read-only.

A collector that fails returns one INFO item saying what could not be checked,
so the brief stays honest instead of silently skipping a source.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Callable, Iterable
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.doctor.system import System
from ai_workbench.secretary import backup, memory_backup, prep_agent, private_chats
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.model import Item, Urgency
from ai_workbench.secretary.prep import DecisionStore, PrepState
from ai_workbench.secretary.work import WorkStore

Collector = Callable[[System, SecretaryConfig, datetime], list[Item]]


class SourceError(RuntimeError):
    pass


def _json_cmd(system: System, cmd: list[str], timeout_s: float = 60) -> object:
    res = system.run(cmd, timeout_s)
    if res.missing:
        raise SourceError(f"找不到指令 {cmd[0]}")
    if res.timed_out:
        raise SourceError(f"{cmd[0]} 逾時")
    if res.rc != 0:
        raise SourceError(f"{cmd[0]} 失敗：{(res.err or res.out).strip()[:200]}")
    try:
        return json.loads(res.out or "null")
    except json.JSONDecodeError as exc:
        raise SourceError(f"{cmd[0]} 輸出不是 JSON") from exc


def _records(data: object, keys: Iterable[str]) -> list[dict]:
    """Accept a list, or a dict holding the list under one of ``keys``."""
    if isinstance(data, list):
        return [d for d in data if isinstance(d, dict)]
    if isinstance(data, dict):
        for key in keys:
            value = data.get(key)
            if isinstance(value, list):
                return [d for d in value if isinstance(d, dict)]
    return []


def _clip(text: object, n: int = 120) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: n - 1] + "…"


# --- GitHub -----------------------------------------------------------------


def github(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    if not cfg.github_enabled or not cfg.github_login:
        return []
    items: list[Item] = []
    login = cfg.github_login
    queries = [
        (f"is:open is:pr review-requested:{login}", Urgency.NORMAL, "等你審查"),
        (f"is:open assignee:{login} label:urgent", Urgency.URGENT, "急件"),
        (f"is:open assignee:{login}", Urgency.INFO, "指派給你"),
    ]
    seen: set[str] = set()
    for q, urgency, label in queries:
        data = _json_cmd(
            system,
            [cfg.gh, "api", "-X", "GET", "search/issues", "-f", f"q={q}", "-f", "per_page=30"],
        )
        for it in _records(data, ["items"]):
            url = it.get("html_url", "")
            if url in seen:
                continue
            seen.add(url)
            repo = url.split("github.com/")[-1].split("/issues/")[0].split("/pull/")[0]
            items.append(
                Item(
                    "github",
                    url,
                    f"[{label}] {repo}#{it.get('number')} {_clip(it.get('title'), 80)}",
                    urgency,
                    url=url,
                )
            )
    for repo in cfg.github_repos:
        data = _json_cmd(
            system,
            [
                cfg.gh,
                "api",
                "-X",
                "GET",
                f"repos/{repo}/actions/runs",
                "-f",
                "branch=main",
                "-f",
                "status=completed",
                "-f",
                "per_page=1",
            ],
        )
        runs = _records(data, ["workflow_runs"])
        if runs and runs[0].get("conclusion") == "failure":
            run = runs[0]
            items.append(
                Item(
                    "github",
                    f"ci:{repo}:{run.get('id')}",
                    f"[CI 失敗] {repo} main：{_clip(run.get('name'), 40)}",
                    Urgency.URGENT,
                    url=run.get("html_url", ""),
                )
            )
    return items


# --- Commitments --------------------------------------------------------------


def commitments(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    items: list[Item] = []
    for c in CommitmentStore(cfg.commitments_file).open():
        who = "平台" if c.owner == "platform" else "你"
        due = c.due_at()
        if due is None:
            items.append(Item("commitment", c.id, f"{who}答應：{c.text}", Urgency.INFO))
            continue
        left = due - now
        if left < timedelta(0):
            items.append(
                Item(
                    "commitment",
                    f"{c.id}:overdue",
                    f"[已逾期] {who}答應：{c.text}",
                    Urgency.URGENT,
                    when=c.due,
                    detail=f"ID {c.id}",
                )
            )
        elif left <= timedelta(hours=cfg.due_now_hours):
            items.append(
                Item(
                    "commitment",
                    f"{c.id}:now",
                    f"[快到期] {who}答應：{c.text}",
                    Urgency.NORMAL,
                    when=c.due,
                    detail=f"ID {c.id}",
                )
            )
        elif left <= timedelta(hours=cfg.due_soon_hours):
            items.append(
                Item(
                    "commitment",
                    f"{c.id}:soon",
                    f"[今明兩天] {who}答應：{c.text}",
                    Urgency.INFO,
                    when=c.due,
                    detail=f"ID {c.id}",
                )
            )
        else:
            items.append(Item("commitment", c.id, f"{who}答應：{c.text}", Urgency.INFO, when=c.due))
    return items


# --- Quota ledger -------------------------------------------------------------


def quota(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    path = Path(cfg.quota_ledger) if cfg.quota_ledger else None
    if path is None or not path.exists():
        return []
    latest: dict[tuple[str, str], dict] = {}
    with path.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            latest[(row.get("provider", ""), row.get("window", ""))] = row
    items: list[Item] = []
    week = now.astimezone(ZoneInfo(cfg.timezone)).strftime("%G-W%V")
    for (provider, window), row in latest.items():
        try:
            used = float(row.get("used_pct") or "")
        except ValueError:
            continue  # blank or UNVERIFIED: nothing to warn about
        stop = cfg.quota_stop.get(provider)
        period = week if window == "weekly" else row.get("date", "")
        if stop is not None and used >= stop:
            items.append(
                Item(
                    "quota",
                    f"{provider}:{window}:stop:{period}",
                    f"[額度] {provider} {window} 已用 {used:.0f}%，到停派門檻 {stop:.0f}%",
                    Urgency.URGENT,
                    detail=f"重置：{row.get('reset_at') or '未知'}",
                )
            )
        elif used >= cfg.quota_warn_pct:
            items.append(
                Item(
                    "quota",
                    f"{provider}:{window}:warn:{period}",
                    f"[額度] {provider} {window} 已用 {used:.0f}%",
                    Urgency.NORMAL,
                    detail=f"重置：{row.get('reset_at') or '未知'}",
                )
            )
    return items


# --- Platform health (doctor) ------------------------------------------------


def platform(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    """Doctor already alerts on its own; here incidents only feed the brief (INFO).

    Only the latest state of each check is reported: a fault that was later
    fixed shows as fixed, so the brief never lists a fault next to its recovery.
    """
    if not cfg.incident_dir:
        return []
    folder = Path(cfg.incident_dir)
    since = now - timedelta(days=1)
    latest: dict[str, tuple[datetime, dict]] = {}
    count: dict[str, int] = {}
    for path in sorted(folder.glob("*.jsonl"))[-2:]:
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            inc = json.loads(line)
            try:
                started = datetime.fromisoformat(inc.get("started_at", ""))
            except ValueError:
                continue
            if started < since:
                continue
            check = inc.get("check") or inc.get("id", "")
            count[check] = count.get(check, 0) + 1
            if check not in latest or started >= latest[check][0]:
                latest[check] = (started, inc)
    items: list[Item] = []
    for check, (_, inc) in sorted(latest.items()):
        fixed = inc.get("outcome") in ("recovered", "resolved", "observed")
        n = count[check]
        if fixed:
            why = f"過去一天出過 {n} 次狀況" if n > 1 else _clip(inc.get("detail"), 40)
            title = f"[平台] {check} 目前正常（{why}，已恢復）"
        else:
            title = f"[平台] {_clip(inc.get('detail'), 60)}（目前仍需要你處理）"
        items.append(
            Item(
                "platform",
                inc.get("id", ""),
                title,
                Urgency.INFO,
                detail="" if fixed else inc.get("owner_step", ""),
            )
        )
    return items


# --- Mail (gog or any command that prints JSON) ------------------------------


def _addr(sender: str) -> str:
    s = sender.lower()
    return s[s.find("<") + 1 : s.find(">")] if "<" in s and ">" in s else s.strip()


def mail(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    if not cfg.mail_enabled or not cfg.mail_command:
        return []
    data = _json_cmd(system, cfg.mail_command, 90)
    vip = [v.lower() for v in cfg.vip_senders]
    mute = [m.lower() for m in cfg.mute_senders]
    words = [w.lower() for w in cfg.urgent_keywords]
    items: list[Item] = []
    for m in _records(data, ["messages", "threads", "items", "results"]):
        sender = str(m.get("from") or m.get("sender") or "")
        subject = str(m.get("subject") or m.get("title") or "(無主旨)")
        addr = _addr(sender)
        if any(x in addr for x in mute):
            continue
        hay = f"{subject} {m.get('snippet', '')}".lower()
        if any(x in addr for x in vip):
            urgency = Urgency.URGENT
        elif any(w in hay for w in words):
            urgency = Urgency.NORMAL
        else:
            urgency = Urgency.INFO
        key = str(m.get("id") or m.get("threadId") or f"{addr}|{subject}")
        items.append(
            Item(
                "mail",
                key,
                f"[信] {_clip(sender, 40)}：{_clip(subject, 70)}",
                urgency,
                detail=_clip(m.get("snippet"), 160),
                untrusted=True,
            )
        )
    return items


# --- Calendar ---------------------------------------------------------------


def _event_time(value: object, tz: ZoneInfo) -> datetime | None:
    if isinstance(value, dict):
        value = value.get("dateTime") or value.get("date")
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=tz)


def calendar(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    if not cfg.calendar_enabled or not cfg.calendar_command:
        return []
    tz = ZoneInfo(cfg.timezone)
    data = _json_cmd(system, cfg.calendar_command, 90)
    events = []
    for e in _records(data, ["events", "items"]):
        start, end = _event_time(e.get("start"), tz), _event_time(e.get("end"), tz)
        if start is None:
            continue
        all_day = (
            isinstance(e.get("start"), dict)
            and "date" in e["start"]
            and "dateTime" not in e["start"]
        )
        events.append((start, end or start, all_day, e))
    events.sort(key=lambda x: x[0])
    items: list[Item] = []
    timed = [x for x in events if not x[2]]
    for start, _end, all_day, e in events:
        eid = str(e.get("id") or f"{start.isoformat()}|{e.get('summary')}")
        label = "全天" if all_day else start.astimezone(tz).strftime("%m/%d %H:%M")
        title = f"[行程] {label} {_clip(e.get('summary') or '(無標題)', 60)}"
        items.append(
            Item("calendar", eid, title, Urgency.INFO, when=start.isoformat(), untrusted=True)
        )
        if not all_day and timedelta(0) <= start - now <= timedelta(minutes=cfg.remind_before_min):
            mins = int((start - now).total_seconds() // 60)
            items.append(
                Item(
                    "calendar",
                    f"{eid}:soon",
                    f"[{mins} 分鐘後] {title[5:]}",
                    Urgency.NORMAL,
                    when=start.isoformat(),
                    untrusted=True,
                )
            )
    latest_end, latest = None, None  # the timed event that ends last so far
    for start, end, _, e in timed:
        if latest is not None and start < latest_end:
            key = f"conflict:{latest.get('id')}:{e.get('id')}"
            when = start.astimezone(tz).strftime("%m/%d %H:%M")
            title = (
                f"[撞期] {_clip(latest.get('summary'), 30)} 與 {_clip(e.get('summary'), 30)}"
                f"（{when}）"
            )
            items.append(
                Item("calendar", key, title, Urgency.NORMAL, when=start.isoformat(), untrusted=True)
            )
        if latest_end is None or end > latest_end:
            latest_end, latest = end, e
    return items


def budget_notice(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    from ai_workbench.router import usage  # noqa: PLC0415

    limit = cfg.budget_notice_usd
    if not limit or not (cfg.spend_ledger or cfg.quota_ledger):
        return []
    path = Path(cfg.spend_ledger or Path(cfg.quota_ledger).with_name("spend.csv"))
    month = now.astimezone(ZoneInfo(cfg.timezone)).strftime("%Y-%m")
    usage.ensure_monthly_fixed(path, month, cfg.monthly_fixed)
    total, _, _ = usage.spend_summary(usage._rows(path), month)
    if total <= limit:
        return []
    text = (
        f"本月已記帳合計 US${total:.2f}，超過 US${limit:g}；"
        f"剩餘 US${cfg.budget_normal_usd - total:.2f}，另有待核對費用"
    )
    return [Item("quota", f"budget-over{limit:g}:{month}", text, Urgency.URGENT)]


def decisions(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    """Prepared decisions wait for the next brief; they never push on their own."""
    if not cfg.prep_enabled:
        return []
    store = DecisionStore(cfg.decisions_file)
    items = []
    for d in store.open():
        options = "／".join(f"{n}. {o}" for n, o in enumerate(d.options, 1))
        detail = f"{options}；推薦：{d.options[d.recommend - 1]}；ID {d.id}"
        if d.untrusted:  # the brief leaves out an outside item's detail: say it all in the title
            title = f"{d.question}（{detail}）"
            items.append(Item("decision", d.id, title, Urgency.INFO, untrusted=True))
        else:
            items.append(Item("decision", d.id, d.question, Urgency.INFO, detail=detail))
    broken = store.broken()
    if broken:
        title = f"決定紀錄有 {broken} 行讀不懂，已略過（{cfg.decisions_file}）"
        items.append(Item("secretary", "decisions-broken", title, Urgency.INFO))
    return items


def preparations(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    """A preparation that never reported back is said out loud, not silently lost."""
    if not cfg.prep_enabled:
        return []
    state = PrepState(cfg)
    data = state.load()
    if cfg.prep_agent and (why := prep_agent.problem(cfg)):
        title = f"準備代理的設定不安全，不開始準備：{why}"
        unsafe = [Item("prep", "agent-settings", title, Urgency.INFO)]
    else:
        unsafe = []
    recent = now - timedelta(days=1)
    return [
        *unsafe,
        *(
            Item("prep", key, f"準備超過 {cfg.prep_hours:g} 小時沒有回報：{key}", Urgency.INFO)
            for key, _ in state.silent(cfg, now)
        ),
        *(
            Item("prep", f"{key}:failed", f"準備沒有完成：{key}（{reason}）", Urgency.INFO)
            for key, reason in data["failed"].items()
            if key in data["done"] and datetime.fromisoformat(data["done"][key]) >= recent
        ),
    ]


RETURNS_TO_NAME = 3  # a task sent back this often is named in the brief


def delegated_work(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    """Verified-and-delivered work waiting for the owner's OK, and work that keeps failing."""
    items = []
    snap = WorkStore(cfg.work_file).snapshot()
    for t in snap.tasks.values():
        if t.problems:
            title = f"工作紀錄有問題，先停下：{t.goal}"
            items.append(Item("work", f"{t.id}:problem", title, Urgency.INFO, detail=f"ID {t.id}"))
        elif t.state == "delivered":
            ev = t.evidence[-1] if t.evidence else {}
            # Counts only: argv can hold paths or tokens (review F13).
            detail = f"在 {t.where}；{len(ev.get('checks', []))} 項驗收全過；ID {t.id}"
            items.append(
                Item("work", t.id, f"做好了，等你確認：{t.goal}", Urgency.INFO, detail=detail)
            )
        elif t.state in ("running", "executed") and t.returns >= RETURNS_TO_NAME:
            title = f"退回 {t.returns} 次還沒過：{t.goal}"
            items.append(Item("work", f"{t.id}:returns", title, Urgency.INFO, detail=f"ID {t.id}"))
    if snap.broken or snap.orphans:
        n = snap.broken + len(snap.orphans)
        items.append(Item("work", "work:broken", f"工作紀錄有 {n} 筆看不懂", Urgency.INFO))
    return items


def backups(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    """Only trouble is named: the last run failed, or there is none, or none for days."""
    seen = backup.last(cfg)
    if not cfg.backup_dir:
        return []
    if not seen:
        title = "還沒有備份紀錄（剛打開的話，背景程序下一輪就會做）"
    elif seen.get("ok") is not True:
        title = f"每日備份失敗：{_clip(seen.get('note'))}"
    elif now - datetime.fromisoformat(seen["at"]) > timedelta(days=backup.STALE_DAYS):
        title = f"已經超過 {backup.STALE_DAYS} 天沒有備份"
    elif memory_backup.second_key_missing(cfg):
        title = "記憶備份的第二把鑰匙還沒確認，筆電壞了會打不開（secretary memory-key show、check）"
    else:
        return []
    return [Item("platform", "backup", title, Urgency.INFO)]


def private_kept(system: System, cfg: SecretaryConfig, now: datetime) -> list[Item]:
    title = private_chats.trouble(cfg, now)
    return [Item("secretary", "private-chats", title, Urgency.INFO)] if title else []


COLLECTORS: dict[str, Collector] = {
    "budget": budget_notice,
    "github": github,
    "commitment": commitments,
    "quota": quota,
    "platform": platform,
    "mail": mail,
    "calendar": calendar,
    "decision": decisions,
    "prep": preparations,
    "work": delegated_work,
    "backup": backups,
    "private": private_kept,
}


def collect(system: System, cfg: SecretaryConfig, now: datetime | None = None) -> list[Item]:
    now = now or system.now()
    items: list[Item] = []
    for name, fn in COLLECTORS.items():
        try:
            items.extend(fn(system, cfg, now))
        except Exception as exc:  # noqa: BLE001 - one broken source must not hide the others
            items.append(
                Item(
                    "secretary",
                    f"error:{name}",
                    f"無法檢查 {name}：{_clip(exc, 120)}",
                    Urgency.INFO,
                )
            )
    return items
