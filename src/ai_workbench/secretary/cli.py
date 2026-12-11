"""Command line: ``python -m ai_workbench.secretary <command> [--config FILE]``.

    observe            list everything found now (JSON with --json)
    checkin [--notify] JSON {fire, message, batch}; --notify hands new items to OpenClaw
    watch              checkin --notify every checkin.interval_min minutes (background)
    brief [--kind K]   digest material (morning|evening|weekly), Markdown
    ack BATCH          mark a delivered batch as told
    push TITLE         send one short phone push through ntfy (also a test)
    jobs [--recreate]  create the OpenClaw automations (brief jobs) if missing
    commit add|list|done|drop|snooze
    orders [--write AGENTS.md]   standing orders for the OpenClaw workspace

The config path can also come from AI_WORKBENCH_SECRETARY_CONFIG.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from zoneinfo import ZoneInfo

from ai_workbench.doctor.system import RealSystem, System
from ai_workbench.secretary import jobs, orders, push
from ai_workbench.secretary.commitments import CommitmentStore, parse_when
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.engine import Secretary, State
from ai_workbench.secretary.notify import hand_to_agent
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
    b = sub.add_parser("brief")
    b.add_argument("--kind", choices=["morning", "evening", "weekly"], default="morning")
    a = sub.add_parser("ack")
    a.add_argument("batch")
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
    csub.add_parser("list")
    for name in ("done", "drop"):
        csub.add_parser(name).add_argument("id")
    sn = csub.add_parser("snooze")
    sn.add_argument("id")
    sn.add_argument("--due", required=True)
    w = sub.add_parser("orders")
    w.add_argument("--write", metavar="AGENTS_MD")
    return p


def run(argv: list[str], system: System, cfg: SecretaryConfig) -> tuple[int, str]:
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
        code, lines = jobs.sync(system, cfg, recreate=args.recreate)
        return code, "\n".join(lines)

    if args.cmd == "watch":
        while True:
            try:
                code, out = run(["checkin", "--notify"], system, cfg)
                if '"fire": true' in out:
                    print(out, flush=True)
            except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
                print(f"secretary checkin failed: {exc!r}", file=sys.stderr, flush=True)
            time.sleep(cfg.interval_min * 60)

    if args.cmd in ("checkin", "brief", "ack"):
        state = State.load(state_path)
        sec = Secretary(cfg, state)
        if args.cmd == "checkin":
            result = sec.checkin(collect(system, cfg, now), now)
            if args.notify and result["fire"]:
                result["notified"] = hand_to_agent(system, cfg, result["message"])
                if not result["notified"]:
                    # OpenClaw is down: forget the batch so the next round offers it again.
                    sec.state.pending.pop(result["batch"], None)
                else:
                    title, prio = push.checkin_title(
                        result["count"], result["urgent"], result["critical"]
                    )
                    result["pushed"] = push.send(cfg, title, prio)
            out = json.dumps(result, ensure_ascii=False)
        elif args.cmd == "brief":
            res = sec.brief(collect(system, cfg, now), now, args.kind)
            out = res["markdown"]
            if res["total"]:
                # The agent replies in the main chat a few seconds later.
                push.send(cfg, push.BRIEF_TITLES[args.kind], 3)
        else:
            n = sec.ack(args.batch, now)
            out = (
                f"已記錄 {n} 件為已告知" if n else f"找不到批次 {args.batch}（可能已記錄或已過期）"
            )
        state.save(state_path)
        return 0, out

    if args.cmd == "commit":
        store = CommitmentStore(cfg.commitments_file)
        local_now = now.astimezone(tz)
        if args.action == "add":
            c = store.add(
                args.text, local_now, parse_when(args.due, now, tz), args.owner, args.source
            )
            return 0, f"已記下 {c.id}：{c.text}" + (f"（期限 {c.due}）" if c.due else "")
        if args.action == "list":
            rows = store.open()
            return 0, "\n".join(
                f"{c.id}  {c.due or '無期限':22} {c.text}" for c in rows
            ) or "（沒有未完成的承諾）"
        try:
            if args.action == "done":
                c = store.done(args.id, local_now)
            elif args.action == "drop":
                c = store.drop(args.id, local_now)
            else:
                c = store.snooze(args.id, parse_when(args.due, now, tz))
        except KeyError as exc:
            return 1, str(exc.args[0])
        return 0, f"{c.id} → {c.status}" + (f"，期限 {c.due}" if c.status == "open" else "")

    block = orders.render(cfg)  # orders
    if args.write:
        path = Path(args.write)
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(orders.splice(current, block), encoding="utf-8")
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


if __name__ == "__main__":
    raise SystemExit(main())
