"""Command line: ``python -m ai_workbench.secretary <command> [--config FILE]``.

    observe            list everything found now (JSON with --json)
    checkin [--notify] JSON {fire, message, batch}; --notify hands new items to OpenClaw
    watch              checkin --notify every checkin.interval_min minutes (background)
    brief [--kind K]   digest material (morning|evening|weekly), Markdown
    reply BATCH [--file F]   save the agent's reply, push to the phone, then mark as told
    ack BATCH          the same without a reply text (older prompts)
    outbox [--last N]  recent notifications: how far each got, and what it said
    push TITLE         send one short phone push through ntfy (also a test)
    jobs [--recreate]  create the OpenClaw automations (brief jobs) if missing
    commit add|list|done|drop|snooze|page|show|move
    space open|list|rename|close
    prep tick|done KEY  prepared work: start what is due (drafts only), or report one finished
    decide add|list|answer|drop   decisions prepared for the owner (shown in briefs)
    work add|check|start|executed|verify|reopen|deliver|accept|list|show   done on evidence
    orders [--write AGENTS.md]   standing orders for the OpenClaw workspace
    backup [--restore EXPORT NEW_FILE]   copy the work record now, or rebuild one
    backup --restore-memory SEALED NEW_FOLDER   open a memory backup with the key
    backup --replace-memory   the memory here is right, even if the backup holds more
    memory-key new|show|check   the key of the memory backup; it is never printed
    usage [--refresh]  whole-service usage and spend in plain language
    usage quota PROVIDER WINDOW PCT [--reset ISO] [--source S]   add a reading
    usage spend ITEM KIND AMOUNT_USD [--personal] [--month YYYY-MM] [--on DATE]   add money

The config path can also come from AI_WORKBENCH_SECRETARY_CONFIG.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
import sys
import threading
import time
import uuid
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench import vendors
from ai_workbench.doctor.system import RealSystem, System
from ai_workbench.panel import chat as panel_chat
from ai_workbench.panel import private as panel_private
from ai_workbench.panel.gateway import STOP, GatewayError
from ai_workbench.router import hints, usage
from ai_workbench.secretary import (
    backup,
    cards,
    claude_login,
    claude_reminder,
    jobs,
    memory_backup,
    orders,
    outbox,
    outside,
    persona,
    prep,
    prep_agent,
    private_chats,
    push,
    sign_ins,
    watcher,
    work,
)
from ai_workbench.secretary.commitments import MAX_LINE, CommitmentStore, page, parse_when
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.engine import Secretary, State, in_quiet_hours
from ai_workbench.secretary.notify import hand_over, hand_to_agent
from ai_workbench.secretary.sources import collect

ENV = "AI_WORKBENCH_SECRETARY_CONFIG"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="secretary")
    p.add_argument("--config", default=os.environ.get(ENV))
    sub = p.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("observe")
    o.add_argument("--json", action="store_true")
    ck = sub.add_parser("checkin")
    ck.add_argument("--notify", action="store_true")
    sub.add_parser("watch")
    pc = sub.add_parser("private")
    pc.add_argument("action", choices=["list", "expire", "forget", "reset-pin"])
    pc.add_argument("key", nargs="?", default="")
    pc.add_argument("--all", action="store_true", help="forget every private conversation")
    bk = sub.add_parser("backup")
    bk.add_argument("--restore", nargs=2, metavar=("EXPORT", "NEW_FILE"))
    bk.add_argument("--restore-memory", nargs=2, metavar=("SEALED", "NEW_FOLDER"))
    bk.add_argument("--replace-memory", action="store_true", help="the old memory may go")
    mk = sub.add_parser("memory-key")
    mk.add_argument("action", choices=["new", "show", "check"])
    b = sub.add_parser("brief")
    b.add_argument("--kind", choices=["morning", "evening", "weekly"], default="morning")
    rp = sub.add_parser("reply")
    rp.add_argument("batch")
    rp.add_argument("--file", default="", help="UTF-8 text file with the full reply")
    sub.add_parser("ack").add_argument("batch")
    ob = sub.add_parser("outbox")
    ob.add_argument("--last", type=int, default=5)
    pu = sub.add_parser("push")
    pu.add_argument("title")
    pu.add_argument("--priority", type=int, default=3)
    jb = sub.add_parser("jobs")
    jb.add_argument("--recreate", action="store_true")
    c = sub.add_parser("commit")
    csub = c.add_subparsers(dest="action", required=True)
    add = csub.add_parser("add")
    add.add_argument("text")
    add.add_argument("--due", default="")
    add.add_argument("--owner", choices=["me", "platform"], default="me")
    add.add_argument("--source", default="")
    add.add_argument("--space", default="", help="project id, see: space list")
    csub.add_parser("list")
    csub.add_parser("show").add_argument("id")
    pg = csub.add_parser("page", help="what the card says; only what is given changes")
    pg.add_argument("id")
    pg.add_argument("--goal", dest="text")
    pg.add_argument("--now", dest="stands")
    pg.add_argument("--next")
    pg.add_argument("--turn", choices=["me", "platform", ""])
    pg.add_argument("--decided", default="", help="one more decision")
    mv = csub.add_parser("move")
    mv.add_argument("id")
    mv.add_argument("--space", default="", help="project id; without it: everyday")
    for name in ("done", "drop"):
        csub.add_parser(name).add_argument("id")
    sn = csub.add_parser("snooze")
    sn.add_argument("id")
    sn.add_argument("--due", required=True)
    sp = sub.add_parser("space")
    ssub = sp.add_subparsers(dest="action", required=True)
    ssub.add_parser("open").add_argument("name")
    ssub.add_parser("list")
    rn = ssub.add_parser("rename")
    rn.add_argument("id")
    rn.add_argument("name")
    ssub.add_parser("close").add_argument("id")
    pr = sub.add_parser("prep")
    psub = pr.add_subparsers(dest="action", required=True)
    psub.add_parser("tick")
    psub.add_parser("done").add_argument("key")
    dc = sub.add_parser("decide")
    dsub = dc.add_subparsers(dest="action", required=True)
    da = dsub.add_parser("add")
    da.add_argument("question")
    da.add_argument("--option", action="append", default=[])
    da.add_argument("--recommend", type=int, default=1)
    da.add_argument("--prep", default="")
    da.add_argument("--card", default="", help="the thing on the list it is about")
    dsub.add_parser("list")
    an = dsub.add_parser("answer")
    an.add_argument("id")
    an.add_argument("choice", type=int)
    dsub.add_parser("drop").add_argument("id")
    wk = sub.add_parser("work")
    wsub = wk.add_subparsers(dest="action", required=True)
    wa = wsub.add_parser("add")
    wa.add_argument("goal")
    wa.add_argument("--check", action="append", default=[])
    wa.add_argument("--output", default="", help="the file the work produces (hashed)")
    wc = wsub.add_parser("check")
    wc.add_argument("id")
    wc.add_argument("check")
    ws = wsub.add_parser("start")
    ws.add_argument("id")
    ws.add_argument("--executor", required=True)
    we = wsub.add_parser("executed")
    we.add_argument("id")
    we.add_argument("--note", default="")
    wsub.add_parser("verify").add_argument("id")
    wd = wsub.add_parser("deliver")
    wd.add_argument("id")
    wd.add_argument("--where", default="")
    wac = wsub.add_parser("accept")
    wac.add_argument("id")
    wac.add_argument("--ref", required=True, help="where the owner said yes")
    wr = wsub.add_parser("reopen")
    wr.add_argument("id")
    wr.add_argument("--why", default="")
    wsub.add_parser("list")
    wsub.add_parser("show").add_argument("id")
    w = sub.add_parser("orders")
    wg = w.add_mutually_exclusive_group()
    wg.add_argument("--write", metavar="AGENTS_MD")
    wg.add_argument("--check", metavar="AGENTS_MD", help="exit 1 if the file is out of date")
    u = sub.add_parser("usage")
    u.add_argument("--refresh", action="store_true", help="read OpenClaw first (about 3 min)")
    usub = u.add_subparsers(dest="action")
    uq = usub.add_parser("quota")
    uq.add_argument("provider")  # any vendor id; checked against the settings
    uq.add_argument("window", choices=sorted(usage.WINDOW_NAMES))
    uq.add_argument("pct", type=float)
    uq.add_argument("--reset", default="")
    uq.add_argument("--source", default="manual")
    uq.add_argument("--note", default="")
    us = usub.add_parser("spend")
    us.add_argument("item")
    us.add_argument("kind", choices=["subscription", "refund", "credits_used", "lane", "other"])
    us.add_argument("amount_usd")
    us.add_argument("--month", default="")
    us.add_argument("--on", default="")
    us.add_argument("--note", default="")
    us.add_argument(
        "--personal",
        action="store_true",
        help="the owner's own use: shown, not counted in the platform total",
    )
    return p


def _ledgers(cfg: SecretaryConfig) -> tuple[Path, Path]:
    quota = cfg.quota_file
    spend = Path(cfg.spend_ledger) if cfg.spend_ledger else quota.with_name("spend.csv")
    return quota, spend


REFRESH_TIMEOUT_S = 600  # `openclaw status --usage` took 3-4 minutes on the laptop (2026-12-11)


def _vendor_on(cfg: SecretaryConfig, vid: str) -> bool:
    vendor = vendors.resolve(cfg.vendors).get(vid)
    return vendor is not None and vendor.enabled


def _refresh_hints(system: System, cfg: SecretaryConfig) -> list[str]:
    """Rewrite the per-turn route hints from the ledger, if the owner set them up (#88)."""
    if not (cfg.router_config and cfg.route_hints):
        return []
    config, out = Path(cfg.router_config), Path(cfg.route_hints)
    try:
        return [hints.refresh(_ledgers(cfg)[0], config, out, system.now, cfg.timezone)]
    except OSError as exc:
        return [f"聊天自動選模型的檔案寫不進去（{type(exc).__name__}）"]


def _read_vendor(
    system: System,
    cfg: SecretaryConfig,
    quota_path: Path,
    v: vendors.Vendor,
    notes: list[str],
    refresh: str,
) -> str:
    """Record what the vendor's own command says. Returns the sign-in status."""
    paused = bool(v.usage_cmd) and _used_a_turn(quota_path, v.id, system.now())
    rows, why, status = vendors.read(
        system, _sign_in_only(v, paused) if paused else v, cfg.openclaw
    )
    if paused:  # not MODEL_TURN's own words: this row must not start another day
        why = f"{v.short} 先停一天不讀額度（上次讀取可能啟動了模型）"
    if rows:
        usage.record_readings(quota_path, rows, refresh=refresh)
        notes.append(f"已從 {v.short} 讀到 {len(rows)} 筆額度")
    if why:
        got = {r["window"] for r in rows}
        missing = tuple(w for w in v.windows or vendors.DEFAULT_WINDOWS if w not in got)
        usage.failed_reading(quota_path, v.id, system.now(), why, missing, refresh=refresh)
        notes.append(why)
    return status


def _sign_in_only(v: vendors.Vendor, paused: bool) -> vendors.Vendor:
    """Without the command that reads the allowance; ``paused`` also where it is the check."""
    return replace(v, usage_cmd=[], check=[] if paused and v.check == v.usage_cmd else v.check)


def _used_a_turn(quota_path: Path, provider: str, now: datetime) -> bool:
    """Reading this vendor cost a model turn in the last day: do not try again yet."""
    return any(
        r.get("provider") == provider
        and vendors.MODEL_TURN in (r.get("source") or "")
        and (t := usage._parse_time(r.get("date", ""))) is not None
        and now - t < timedelta(days=1)
        for r in usage._rows(quota_path)
    )


def refresh_usage(system: System, cfg: SecretaryConfig, *, scheduled: bool = False) -> str:
    """Append every enabled vendor's quota readings to the ledger. Returns a short note.

    The note is also kept in ``state_dir/usage-refresh.txt``: the background
    watcher has no console, so a failure would otherwise go unseen.

    Only the watcher passes ``scheduled``: it alone counts sign-in failures, so manual
    refreshes neither speed up a reminder nor write its state file.
    """
    quota_path = _ledgers(cfg)[0]
    refresh = uuid.uuid4().hex[:12]  # on every row, so one refresh is never taken for two
    notes: list[str] = []
    data = None
    failed = ""
    try:
        res = system.run([cfg.openclaw, "status", "--usage", "--json"], REFRESH_TIMEOUT_S)
    except OSError as exc:
        failed = type(exc).__name__
    else:
        if res.rc != 0:
            failed = "逾時" if res.timed_out else f"結束碼 {res.rc}"
        else:
            try:
                data = usage.parse_openclaw(res.out)
            except ValueError:
                failed = "輸出看不懂"
    active = vendors.enabled(vendors.resolve(cfg.vendors))
    by_openclaw = {v.openclaw: v.id for v in active if v.openclaw}
    # usage_live_providers can silence a built-in vendor; one added in settings is expected.
    expected = tuple(
        vid
        for vid in by_openclaw.values()
        if vid in cfg.usage_live_providers or vid not in vendors.BUILTIN
    )
    if data is None:
        why = f"OpenClaw 額度讀取失敗（{failed}）"
        notes.append(why)
        gaps = dict.fromkeys(expected, why)
    else:
        rows = usage.openclaw_readings(data, system.now(), by_openclaw)
        usage.record_readings(quota_path, rows, refresh=refresh)
        notes.append(f"已從 OpenClaw 讀到 {len(rows)} 筆即時額度")
        gaps = usage.openclaw_gaps(data, expected, by_openclaw)
        labels = {v.id: v.label for v in active}
        notes += [f"{labels[p]} 讀不到：{why}" for p, why in gaps.items()]
    # A failed read is recorded as unverified, so an old number is never reused as current.
    fallback = {v.id: v for v in active if v.openclaw and v.usage_cmd}
    checks = {}
    for provider, why in gaps.items():
        if provider in fallback:
            status = _read_vendor(system, cfg, quota_path, fallback[provider], notes, refresh)
            if fallback[provider].check:
                checks[provider] = status
        else:
            usage.failed_reading(quota_path, provider, system.now(), why, refresh=refresh)
    for v in active:
        if v.id in checks:
            continue
        if v.id in fallback:
            # its numbers are settled above: only the sign-in is left
            v = _sign_in_only(v, _used_a_turn(quota_path, v.id, system.now()))
        if v.usage_cmd or (scheduled and v.watch and v.check):
            checks[v.id] = _read_vendor(system, cfg, quota_path, v, notes, refresh)
        elif not v.check and v.id in expected and data is not None:
            checks[v.id] = vendors.openclaw_sign_in(data, v, v.id in gaps)
    if scheduled:
        watched = {v.id: checks[v.id] for v in active if v.watch and v.id in checks}
        try:
            sign_ins.record(Path(cfg.state_dir) / "sign-ins.json", watched)
        except OSError as exc:
            print(f"sign-in checks not saved: {type(exc).__name__}", file=sys.stderr)
    # After the gaps are recorded, so a failed read also ends the last hint.
    notes += _refresh_hints(system, cfg)
    note = "；".join(notes)
    stamp = system.now().astimezone(ZoneInfo(cfg.timezone)).strftime("%m/%d %H:%M")
    path = Path(cfg.state_dir) / "usage-refresh.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{stamp} {note}\n", encoding="utf-8")
    return note


SESSIONS_TIMEOUT_S = 60


def poll_platform_activity(system: System, cfg: SecretaryConfig) -> int:
    """Log OpenClaw sessions that used tokens since the last poll as platform activity."""
    from ai_workbench.router import attribution

    res = system.run([cfg.openclaw, "sessions", "--all-agents", "--json"], SESSIONS_TIMEOUT_S)
    if res.rc != 0:
        return 0
    try:
        data = usage.parse_openclaw(res.out)
    except ValueError:
        return 0
    act_path = _ledgers(cfg)[0].with_name(attribution.ACTIVITY_FILE)
    state = Path(cfg.state_dir) / "sessions-tokens.json"
    return attribution.poll(data, state, act_path, system.now())


def _last_refresh(cfg: SecretaryConfig) -> str:
    path = Path(cfg.state_dir) / "usage-refresh.txt"
    if not path.exists():
        return ""
    return f"上次自動讀 OpenClaw：{path.read_text(encoding='utf-8').strip()}"


def _usage(args: argparse.Namespace, system: System, cfg: SecretaryConfig) -> tuple[int, str]:
    now = system.now()
    tz = ZoneInfo(cfg.timezone)
    quota_path, spend_path = _ledgers(cfg)
    table = vendors.resolve(cfg.vendors)
    if args.action == "quota":
        if args.provider not in table and args.provider != "local":
            return 1, f"沒有這一家：{args.provider}（可用：{'、'.join(sorted(table))}）"
        reset = args.reset
        if reset and usage._parse_time(reset) is None:
            return 1, f"重置時間看不懂：{reset}（用 ISO，例如 2026-12-12T02:00+08:00）"
        row = usage.record_quota(
            quota_path, now, args.provider, args.window, args.pct, reset, args.source, args.note
        )
        done = f"已記錄 {row['provider']} {row['window']} {row['used_pct']}%"
        return 0, "；".join([done, *_refresh_hints(system, cfg)])
    if args.action == "spend":
        month = args.month or now.astimezone(tz).strftime("%Y-%m")
        on = args.on or now.astimezone(tz).date().isoformat()
        usage.record_spend(
            spend_path,
            month,
            args.item,
            args.kind,
            args.amount_usd,
            on,
            args.note,
            "personal" if args.personal else "platform",
        )
        return 0, f"已記錄 {month} {args.item} US${args.amount_usd}"
    note = refresh_usage(system, cfg) + "\n\n" if args.refresh else ""
    budget = usage.Budget(
        cfg.budget_normal_usd, cfg.budget_max_usd, cfg.budget_notice_usd, cfg.monthly_fixed
    )
    text = note + usage.report(
        quota_path,
        spend_path,
        system.now(),
        tz,
        budget,
        vendors.report_names(table),
        frozenset(v.id for v in table.values() if not v.enabled),
    )
    last = "" if args.refresh else _last_refresh(cfg)
    return 0, text + (f"\n{last}" if last else "")


def _remind_claude_login(system: System, cfg: SecretaryConfig) -> bool:
    now = system.now().astimezone(ZoneInfo(cfg.timezone))
    if not (cfg.claude_login_renew and _vendor_on(cfg, "claude") and push.enabled(cfg)):
        return False

    def send(title: str, how: str) -> bool:
        return push.send(cfg, title, 4, how)

    return claude_reminder.remind(
        Path(cfg.state_dir) / "claude-login-reminder.json",
        now,
        None if in_quiet_hours(cfg, now) else send,
    )


def _remind_sign_ins(system: System, cfg: SecretaryConfig) -> list[str]:
    now = system.now().astimezone(ZoneInfo(cfg.timezone))
    if not push.enabled(cfg) or in_quiet_hours(cfg, now):
        return []
    return sign_ins.remind(
        Path(cfg.state_dir) / "sign-ins.json",
        now,
        {v.id: v.short for v in vendors.enabled(vendors.resolve(cfg.vendors)) if v.watch},
        lambda title, how: push.send(cfg, title, 4, how),
    )


FLUSH_EVERY_S = 120
# One push asks ntfy (15 s) and then sends (15 s); a little more to write down the answer.
STOP_WAIT_S = 40.0


def _look_after_pushes(system: System, cfg: SecretaryConfig, stop: threading.Event) -> None:
    """Until the watcher ends: every 2 minutes, send what the phone is owed."""
    while not stop.is_set():
        try:
            outbox.tend(cfg, system, stop.is_set)
        except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
            print(f"outbox failed: {exc!r}", file=sys.stderr, flush=True)
        stop.wait(FLUSH_EVERY_S)


def _prepare(system: System, cfg: SecretaryConfig) -> None:
    try:
        code, out = run(["prep", "tick"], system, cfg)
        if code:
            print(out, file=sys.stderr, flush=True)
    except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
        print(f"prep tick failed: {exc!r}", file=sys.stderr, flush=True)


def _private(args: argparse.Namespace, cfg: SecretaryConfig, now: datetime) -> tuple[int, str]:
    """Only keys and times are printed, never words."""
    if args.action == "forget" and bool(args.key) == args.all:
        return 1, "要寫哪一段（secretary private list 看得到），或 --all 全部刪"
    if args.action == "reset-pin":
        gone = panel_private.reset(cfg)
        return 0, "PIN 和指紋都清掉了，下次在小窗重新設定" if gone else "還沒有設 PIN"
    lines, ok = [], True
    try:
        limit = private_chats.keep_days(cfg)
        with panel_chat._gateway(cfg, STOP, 60.0) as gw:
            if args.action == "list":
                found = private_chats.rows(gw.call, private_chats._agent(cfg))
                return 0, "\n".join(r["key"] for r in found) or "沒有私密對話"
            try:
                if args.action == "forget":
                    n = private_chats.forget_now(gw.call, cfg, args.key)
                    lines.append(f"刪掉了 {n} 段私密對話；OpenClaw 的壓縮備份稍後自己清掉")
                elif limit:
                    gone, failed = private_chats.expire(gw.call, cfg, now)
                    ok = not failed
                    lines.append(f"刪掉 {gone} 段過期的私密對話")
                    if failed:
                        lines.append(f"{failed} 段這次刪不掉")
                else:
                    lines.append("沒有設期限（[private] private_keep_days = 0），沒有刪任何一段")
            except private_chats.PrivateChatsError as exc:  # what did go may have left files
                ok = False
                lines.append(f"私密對話：{exc}")
            new, stuck = private_chats.sweep(gw.call, cfg, now)
            if new:
                lines.append(f"還有 {new} 個新的壓縮檔，一小時後 secretary private expire 才會清掉")
            if stuck:
                ok = False
                lines.append(f"還有 {stuck} 個壓縮檔刪不掉，可能有別的程式正在用")
    except (private_chats.PrivateChatsError, GatewayError) as exc:
        ok = False
        lines.append(f"私密對話：{exc}")
    if args.action == "expire" and cfg.private_keep_days:
        private_chats.note(cfg, ok, now)
    return (0 if ok else 1), "\n".join(lines)


def _watch(system: System, cfg: SecretaryConfig) -> None:
    renew = cfg.claude_login_renew and _vendor_on(cfg, "claude")
    if renew:
        threading.Thread(
            target=claude_login.keep_fresh,
            args=(Path(cfg.state_dir) / "claude-login.log",),
            daemon=True,
        ).start()
    # Its own thread: reading usage can take 10 minutes, and a push should not wait.
    stop = threading.Event()
    pusher = preparer = None
    last_refresh = float("-inf")
    try:
        while True:
            if pusher is None or not pusher.is_alive():  # should not die; if it does, again
                pusher = threading.Thread(
                    target=_look_after_pushes,
                    args=(system, cfg, stop),
                    name="pushes",
                    daemon=True,
                )
                pusher.start()
            try:
                code, out = run(["checkin", "--notify"], system, cfg)
                if '"fire": true' in out:
                    print(out, flush=True)
            except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
                print(f"secretary checkin failed: {exc!r}", file=sys.stderr, flush=True)
            # Its own thread: the restricted agent is waited for, up to half an hour a job.
            if cfg.prep_enabled and (preparer is None or not preparer.is_alive()):
                preparer = threading.Thread(
                    target=_prepare, args=(system, cfg), name="prep", daemon=True
                )
                preparer.start()
            if cfg.platform_activity_poll:
                try:
                    poll_platform_activity(system, cfg)
                except Exception as exc:  # noqa: BLE001
                    print(f"activity poll failed: {exc!r}", file=sys.stderr, flush=True)
            if (
                cfg.usage_refresh_min
                and time.monotonic() - last_refresh >= cfg.usage_refresh_min * 60
            ):
                last_refresh = time.monotonic()
                try:
                    # no model call: OpenClaw reads its own usage bars
                    guard = claude_login.not_renewing if renew else nullcontext
                    with guard():
                        refresh_usage(system, cfg, scheduled=True)
                except Exception as exc:  # noqa: BLE001
                    print(f"usage refresh failed: {exc!r}", file=sys.stderr, flush=True)
            for remind in (_remind_claude_login, _remind_sign_ins):
                try:
                    remind(system, cfg)
                except Exception as exc:  # noqa: BLE001
                    print(f"sign-in reminder failed: {exc!r}", file=sys.stderr, flush=True)
            try:
                if backup.due(cfg, system.now()):
                    run(["backup"], system, cfg)
            except Exception as exc:  # noqa: BLE001
                print(f"backup failed: {exc!r}", file=sys.stderr, flush=True)
            try:
                if private_chats.due(cfg, system.now()):
                    run(["private", "expire"], system, cfg)
            except Exception as exc:  # noqa: BLE001
                print(f"private chats failed: {type(exc).__name__}", file=sys.stderr, flush=True)
            time.sleep(cfg.interval_min * 60)
    finally:
        stop.set()
        # Let a push that is on its way be written down, or the next watcher has to ask
        # ntfy about it first. Bounded: if it takes longer, that is what happens.
        if pusher is not None and pusher.is_alive():
            pusher.join(STOP_WAIT_S)


def _decided(cfg: SecretaryConfig, d: prep.Decision, chosen: str, now: datetime) -> None:
    """Put an answer on its card's page, once: the card's conversation has to know it."""
    asked = " ".join(d.question.split())[: MAX_LINE // 2]
    words = f"{asked}：{' '.join(chosen.split())}"[:MAX_LINE]
    CommitmentStore(cfg.commitments_file).write_page(d.card, now, decided=words, ref=d.id)
    cards.refresh(cfg)


def _run_impl(argv: list[str], system: System, cfg: SecretaryConfig) -> tuple[int, str]:
    args = _parser().parse_args(argv)
    now = system.now()
    tz = ZoneInfo(cfg.timezone)
    state_path = Path(cfg.state_dir) / "state.json"

    if args.cmd == "observe":
        items = collect(system, cfg, now)
        if args.json:
            return 0, json.dumps([i.to_dict() for i in items], ensure_ascii=False, indent=1)
        return 0, "\n".join(
            f"{int(i.urgency)} {i.source:10} {i.title}" for i in items
        ) or "（沒有事項）"

    if args.cmd == "push":
        if not push.enabled(cfg):
            return 1, "推播未開啟：secretary.toml 的 [push] 要設 ntfy_enabled = true 和 ntfy_topic"
        ok = push.send(cfg, args.title, args.priority)
        return (0, "已推播") if ok else (1, "推播失敗（連不到 ntfy 伺服器？）")

    if args.cmd == "jobs":
        if cfg.reports:
            code, lines = jobs.sync(system, cfg, recreate=args.recreate)
        else:
            code, lines = jobs.clear(system, cfg)
            lines = lines or ["回報是關的（[checkin] reports = false），沒有排程要移除"]
        lines.append(
            "剛改過 reports 的話，還要重新啟動 secretary watch，再執行 secretary orders --write"
        )
        return code, "\n".join(lines)

    if args.cmd == "private":
        return _private(args, cfg, now)

    if args.cmd == "usage":
        return _usage(args, system, cfg)

    if args.cmd == "backup":
        if args.restore:
            try:
                n = backup.restore(Path(args.restore[0]), Path(args.restore[1]))
            except (backup.BackupError, OSError, ValueError) as exc:
                return 1, f"還原失敗：{exc}"
            except (sqlite3.Error, KeyError, TypeError) as exc:
                return 1, f"還原失敗：匯出檔內容不對（{type(exc).__name__}）"
            return 0, f"已還原 {n} 筆到 {args.restore[1]}"
        if args.restore_memory:
            sealed, folder = map(Path, args.restore_memory)
            try:
                done, kept = memory_backup.restore(cfg, sealed, folder)
            except (memory_backup.MemoryBackupError, OSError, ValueError, KeyError) as exc:
                return 1, f"還原失敗：{exc}"
            more = f"；這台電腦原本的備份移到 {kept}" if kept else ""
            return 0, f"已還原到 {folder}：{'、'.join(p.name for p in done)}{more}"
        ok, note = backup.run(system, cfg, replace_memory=args.replace_memory)
        return (0 if ok else 1), note

    if args.cmd == "memory-key":
        return _memory_key(args.action, cfg)

    if args.cmd == "watch":
        try:
            with watcher.running(cfg):
                _watch(system, cfg)
        except TimeoutError:
            return 0, "已經有一個祕書背景程序在跑，這個不啟動"

    if args.cmd in ("reply", "ack"):
        text = ""
        if args.cmd == "reply" and args.file:
            try:
                text = Path(args.file).read_text(encoding="utf-8-sig")
            except (OSError, UnicodeDecodeError) as exc:
                return 1, f"讀不到回覆檔 {args.file}（{type(exc).__name__}），請重寫後再執行一次"
        return 0, outbox.reply(cfg, system, args.batch, text)

    if args.cmd == "outbox":
        return 0, outbox.show(cfg, args.last)

    if args.cmd in ("checkin", "brief"):
        if args.cmd == "brief" or args.notify:
            outbox.tend(cfg, system)  # what an earlier process left unfinished goes first
        # The watcher, the agent's reply and the briefs are separate processes: each
        # load-decide-save holds the lock. Slow work (sources, OpenClaw) stays outside it.
        items = collect(system, cfg, now)
        who = persona.from_config(cfg)
        owes_push = push.enabled(cfg)
        if args.cmd == "checkin" and args.notify:
            try:
                outside.write(cfg, items, now)
            except OSError as exc:  # the panel says it is old; reminders still go out
                print(f"outside.json not written: {type(exc).__name__}", file=sys.stderr)
        with prep.locked(state_path):
            sec = Secretary(cfg, State.load(state_path))
            if args.cmd == "checkin":
                if args.notify and owes_push:  # before the check-in: it says all that is new
                    told = sec.nudge(items, now)
                    if told["fire"]:
                        title, prio = push.nudge_title(told["count"], told["top"], who)
                        sec.arm(told["batch"], title, prio, told["text"])
                        sec.state.pending[told["batch"]]["lists"] = told["lists"]
                        sec.save_result(told["batch"], told["text"], now)
                result = sec.checkin(items, now)
                if args.notify and result["fire"] and owes_push:
                    title, prio = push.checkin_title(
                        result["count"], result["urgent"], result["critical"], who
                    )
                    sec.arm(result["batch"], title, prio, result["message"])
            else:
                res = sec.brief(items, now, args.kind)
                if res["total"] and owes_push:
                    title = push.brief_title(args.kind, who)
                    sec.arm(res["batch"], title, 3, res["markdown"])
                    sec.supersede(args.kind, res["batch"])
                    sec.carry_work(res["batch"], items)
            sec.state.save(state_path)
        if args.cmd == "brief":
            return 0, res["markdown"]
        if args.notify and result["fire"]:
            result["notified"], unclear = hand_over(system, cfg, result["message"])
            if not result["notified"] and not unclear:
                # OpenClaw is down: nobody was told, so the next round offers it again.
                with prep.locked(state_path):
                    sec = Secretary(cfg, State.load(state_path))
                    sec.withdraw(result["batch"], now)
                    sec.state.save(state_path)
        return 0, json.dumps(result, ensure_ascii=False)

    if args.cmd == "commit":
        store = CommitmentStore(cfg.commitments_file)
        local_now = now.astimezone(tz)
        if args.action == "add":
            try:
                c = store.add(
                    args.text,
                    local_now,
                    parse_when(args.due, now, tz),
                    args.owner,
                    args.source,
                    space=args.space,
                )
            except KeyError as exc:
                return 1, str(exc.args[0])
            return 0, f"已記下 {c.id}：{c.text}" + (f"（期限 {c.due}）" if c.due else "")
        if args.action == "list":
            rows = store.open()
            return 0, "\n".join(
                f"{c.id}  {c.due or '無期限':22} {c.text}" for c in rows
            ) or "（沒有未完成的承諾）"
        try:
            if args.action == "page":
                c = store.write_page(
                    args.id,
                    local_now,
                    text=args.text,
                    stands=args.stands,
                    next=args.next,
                    turn=args.turn,
                    decided=args.decided,
                )
            elif args.action == "move":
                c = store.move(args.id, args.space)
            elif args.action == "show":
                c = store._require(args.id)
            if args.action in ("page", "move", "show"):
                cards.refresh(cfg)
                there = store.spaces().get(c.space)
                return 0, page(c, there.name if there else "")
            if args.action == "done":
                c = store.done(args.id, local_now)
            elif args.action == "drop":
                c = store.drop(args.id, local_now)
            else:
                c = store.snooze(args.id, parse_when(args.due, now, tz))
        except (KeyError, ValueError) as exc:
            return 1, str(exc.args[0])
        cards.refresh(cfg)
        return 0, f"{c.id} → {c.status}" + (f"，期限 {c.due}" if c.status == "open" else "")

    if args.cmd == "space":
        store = CommitmentStore(cfg.commitments_file)
        if args.action == "list":
            rows = [f"{s.id}  {s.name}" for s in store.spaces().values() if s.status == "open"]
            return 0, "\n".join(rows) or "（還沒有專案，都在日常）"
        try:
            if args.action == "open":
                s = store.open_space(args.name)
            elif args.action == "rename":
                s = store.rename_space(args.id, args.name)
            else:
                s = store.close_space(args.id)
        except (KeyError, ValueError) as exc:
            return 1, str(exc.args[0])
        cards.refresh(cfg)
        return 0, f"{s.id}  {s.name}" + ("（已收起來）" if s.status == "closed" else "")

    if args.cmd == "prep":
        state = prep.PrepState(cfg)
        if args.action == "done":
            try:
                state.mark_done(args.key, now)
            except KeyError as exc:
                return 1, str(exc.args[0])
            return 0, f"已記錄 {args.key} 準備完成"
        if not cfg.prep_enabled:
            return 0, json.dumps({"enabled": False, "started": []})
        try:
            jobs_now = prep.due_jobs(cfg, now, state.load()["started"])
        except ValueError as exc:
            return 1, f"[prep] 設定有誤：{exc}"
        started, failed = [], []
        for job in jobs_now:
            # Asked before every job: the one before may have taken half an hour.
            if cfg.prep_agent:
                if not prep_agent.ready(system, cfg):
                    return 1, "OpenClaw 沒有回應，下次檢查再開始準備"
                if why := prep_agent.problem(cfg):  # last: asking can take two minutes
                    return 1, f"準備代理的設定不安全，不開始準備：{why}"
                now = system.now()
            # Claim first: a second watcher or a manual tick cannot start it twice, and a
            # crash after the handoff leaves it started (named in the brief), not repeated.
            if not state.claim(job.key, now):
                continue
            if cfg.prep_agent:  # one at a time, each to its end
                try:
                    why = prep_agent.prepare(system, cfg, state, job)
                except Exception as exc:  # noqa: BLE001 - one bad job must not stop the others
                    why = f"程式錯誤 {type(exc).__name__}"
                    state.mark_failed(job.key, why, system.now())
                (failed if why else started).append(job.key)
                continue
            try:
                ok = hand_to_agent(system, cfg, prep.prep_message(job, cfg.self_command))
            except Exception:  # noqa: BLE001 - one bad handoff must not stop the others
                ok = False
            if ok:
                started.append(job.key)
            else:
                state.unclaim(job.key)  # OpenClaw did not take it: try again next tick
                failed.append(job.key)
        out = {"enabled": True, "started": started, "failed": failed}
        return 0, json.dumps(out, ensure_ascii=False)

    if args.cmd == "decide":
        store = prep.DecisionStore(cfg.decisions_file)
        local_now = now.astimezone(tz)
        try:
            if args.action == "add":
                state = prep.PrepState(cfg)
                if args.prep and args.prep not in state.load()["started"]:
                    return 1, f"沒有開始過的準備：{args.prep}"
                if args.card:
                    CommitmentStore(cfg.commitments_file)._require(args.card)
                d = store.add(
                    args.question,
                    args.option,
                    args.recommend,
                    local_now,
                    args.prep,
                    card=args.card,
                )
                if args.prep:
                    state.mark_done(args.prep, now)
                return 0, f"已記下 {d.id}，會放進下一則晨報或晚間收尾"
            if args.action == "list":
                rows = []
                for d in store.open():
                    opts = "　".join(
                        f"{n}. {o}" + ("（推薦）" if n == d.recommend else "")
                        for n, o in enumerate(d.options, 1)
                    )
                    rows.append(f"{d.id}  {d.question}  {opts}")
                return 0, "\n".join(rows) or "（沒有等你決定的事）"
            if args.action == "answer":
                d = store.all().get(args.id)
                again = d and d.card and d.status == "answered" and d.answer == args.choice
                if not again:  # the same answer once more only finishes the card's page
                    d = store.answer(args.id, args.choice, local_now)
                chosen = d.options[d.answer - 1]
                if d.card and not d.untrusted:
                    try:
                        _decided(cfg, d, chosen, local_now)
                    except (OSError, ValueError):
                        return 1, f"{d.id} 的選擇記下了，但還沒寫進 {d.card} 的紀錄；再執行一次就好"
                return 0, f"{d.id} → 選 {d.answer}. {chosen}"
            store.drop(args.id)
            return 0, f"{args.id} → 不用決定了"
        except (KeyError, ValueError) as exc:
            return 1, str(exc.args[0])

    if args.cmd == "work":
        store = work.WorkStore(cfg.work_file)
        local_now = now.astimezone(tz)
        try:
            if args.action == "add":
                checks = [work.parse_check(c) for c in args.check]
                t = store.add(args.goal, checks, local_now, output=args.output)
                return 0, f"已建立 {t.id}：{t.goal}（{len(t.checks)} 個驗收條件）"
            if args.action == "check":
                t = store.add_check(args.id, work.parse_check(args.check), local_now)
            elif args.action == "start":
                t = store.start(args.id, args.executor, local_now)
            elif args.action == "executed":
                t = store.executed(args.id, local_now, args.note)
            elif args.action == "verify":
                t = work.verify(store, args.id, system, local_now)
                ev = t.evidence[-1]
                return (
                    0 if ev["passed"] else 2
                ), f"{t.id} 驗收{'通過' if ev['passed'] else '沒過，退回'}：{ev['why']}"
            elif args.action == "deliver":
                t = store.deliver(args.id, args.where, local_now)
                outbox.tend(cfg, system)
            elif args.action == "reopen":
                t = store.reopen(args.id, local_now, args.why)
            elif args.action == "accept":
                t = store.accept(args.id, local_now, ref=args.ref)
            elif args.action == "list":
                rows = store.all().values()
                return 0, "\n".join(
                    f"{t.id}  {t.state:9} {'紀錄有問題 ' if t.problems else ''}{t.goal}"
                    for t in rows
                    if t.state != "accepted"
                ) or "（沒有進行中的工作）"
            else:
                t = store.get(args.id)
                return 0, json.dumps(t.__dict__, ensure_ascii=False, indent=1)
        except (KeyError, ValueError) as exc:
            return 1, str(exc.args[0])
        return 0, f"{t.id} → {t.state}"

    block = orders.render(cfg)  # orders
    for problem in persona.from_config(cfg).problems:
        # the block above already fell back to 祕書/老闆; say why
        print(f"persona 設定沒套用：{problem}", file=sys.stderr, flush=True)
    if args.check:
        path = Path(args.check)
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            fresh = orders.splice(current, block)
        except ValueError as exc:
            return 1, str(exc)
        if fresh == current:
            return 0, f"{path} 是最新的"
        return 1, f'{path} 和設定不一致，請用同一份設定執行 secretary orders --write "{path}"'
    if args.write:
        path = Path(args.write)
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        try:
            fresh = orders.splice(current, block)
        except ValueError as exc:
            return 1, str(exc)
        path.write_text(fresh, encoding="utf-8")
        return 0, f"已更新 {path}"
    return 0, block


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--config", default=os.environ.get(ENV))
    known, _ = pre.parse_known_args(argv)
    cfg = load_config(known.config)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    code, out = run(argv, RealSystem(), cfg)
    print(out, file=sys.stdout if code == 0 else sys.stderr)
    return code


def _memory_key(action: str, cfg: SecretaryConfig) -> tuple[int, str]:
    """The key itself is never printed: what a program prints can end up in a chat."""
    try:
        if action == "new":
            return 0, f"鑰匙做好了，放在 {memory_backup.new_key(cfg)}"
        if action == "show":
            if memory_backup.show_key(cfg):
                return 0, "已經用記事本打開，請把 AIWB 開頭那一行存進密碼管理器"
            return 1, f"請自己打開 {cfg.memory_key}"
        same = memory_backup.check_key(cfg, getpass.getpass("貼上密碼管理器裡的鑰匙："))
        return (0, "對，這把打得開備份") if same else (1, "不是同一把，請重新存一次")
    except (memory_backup.MemoryBackupError, OSError) as exc:
        return 1, str(exc)


def run(argv: list[str], system: System, cfg: SecretaryConfig) -> tuple[int, str]:
    """Events cover this CLI, not external Gateway sessions or model workers."""
    path = _ledgers(cfg)[0].with_name("task-events.jsonl")
    task_id = uuid.uuid4().hex
    # Never log argv: spend notes and message payloads may contain private data.
    task = "secretary:" + _parser().parse_args(argv).cmd

    def event(phase, result):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    dict(
                        time=system.now().isoformat(),
                        task_id=task_id,
                        task=task,
                        phase=phase,
                        model="local Python; no model call",
                        result=result,
                        quota_consumed=0,
                    ),
                    ensure_ascii=False,
                )
                + "\n"
            )

    event("start", "待驗證")
    try:
        result = _run_impl(argv, system, cfg)
    except BaseException:
        event("end", "失敗")
        raise
    event("end", "完成" if result[0] == 0 else "失敗")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
