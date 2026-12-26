"""``python -m ai_workbench.setup``: install, change and remove (docs/setup.md).

apply [--answers FILE]   do everything that is not done yet; FILE: {"claude": true, ...}
questions                every question with its default, as JSON
connect chatgpt|claude   the vendor's own sign-in, in this window
start | stop             the background programs
remove                   stop and unregister everything; settings and memory stay
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

from ai_workbench import vendors
from ai_workbench.filelock import locked
from ai_workbench.setup import answers, service, steps
from ai_workbench.setup.layout import Layout, default_root


def answers_file(at: Layout) -> Path:
    return at.config / "answers.json"


def prepare(at: Layout, given: dict) -> dict:
    """The saved answers with ``given`` over them, complete, checked and saved again."""
    a = answers.complete(answers.load(answers_file(at)) | given)
    a["port"] = a["port"] or steps.free_port()
    answers.save(answers_file(at), a)
    return a


def _apply(at: Layout, given: dict) -> int:
    def report(step: steps.Step, state: str) -> None:
        print(f"{'✓' if state == 'done' else '…'} {step.title}", flush=True)

    with locked(at.state / "setup" / "apply", 1.0):
        c = steps.Ctx(at, prepare(at, given), say=lambda text: print(f"  {text}", flush=True))
        worked = steps.apply(c, report=report)
    print(f"完成，這次做了 {worked} 步")
    return 0


def _connect(at: Layout, vendor: str) -> int:
    os.environ.update(steps.environment(at))
    cmd = list(vendors.resolve()[vendor].login)
    if cmd[0] == "openclaw":  # never a bare one: it would sign in to somebody's own OpenClaw
        cmd[0] = str(at.openclaw)
    elif found := steps.claude(at):
        cmd[0] = found
    return subprocess.call(cmd)  # noqa: S603 - the vendor's own command


def _remove(at: Layout) -> int:
    os.environ.update(steps.environment(at))
    service.clear_autostart()
    stopped = service.stop(at)
    c = steps.Ctx(at, {})
    if at.openclaw.exists() and (service.WINDOWS or service.systemd()):
        c.system.run([str(at.openclaw), "gateway", "uninstall"], 300)
    if stopped:
        done = c.applied()
        done.pop("running", None)
        answers.write(c.applied_file, json.dumps(done, ensure_ascii=False))
    print(f"已經停下來，也不會再自動啟動。你的設定、紀錄和記憶還在：{at.root}")
    return 0 if stopped else 1


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # pythonw has none
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    p = argparse.ArgumentParser(
        prog="python -m ai_workbench.setup",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--root", type=Path, default=default_root(), help="the installation's folder")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("apply").add_argument("--answers", type=Path)
    sub.add_parser("questions")
    sub.add_parser("connect").add_argument("vendor", choices=["chatgpt", "claude"])
    sub.add_parser("start").add_argument("--gateway-port", type=int, default=0)
    sub.add_parser("stop")
    sub.add_parser("remove")
    args = p.parse_args(argv)
    try:
        at = Layout(args.root.expanduser())
        if args.command == "apply":
            given = json.loads(args.answers.read_text("utf-8")) if args.answers else {}
            if not isinstance(given, dict):
                raise ValueError('答案檔要是 {"題目": 答案}')
            return _apply(at, given)
        if args.command == "questions":
            rows = [dataclasses.asdict(q) for q in answers.QUESTIONS]
            print(json.dumps(rows, ensure_ascii=False, indent=1))
            return 0
        if args.command == "connect":
            return _connect(at, args.vendor)
        if args.command == "start":
            os.environ.update(steps.environment(at))
            keep = service.end_together()  # noqa: F841
            return 0 if service.serve(at, sys.executable, args.gateway_port) else 1
        if args.command == "stop":
            return 0 if service.stop(at) else 1
        return _remove(at)
    except TimeoutError:
        print("設定程式已經在跑了", file=sys.stderr)
    except (steps.SetupError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
