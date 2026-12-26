"""``python -m ai_workbench.setup``: install, change and remove (docs/setup.md).

wizard [--no-browser] [--port N]   the setup page in the browser
apply [--answers FILE]   do everything that is not done yet; FILE: {"claude": true, ...}
questions                every question with its default, as JSON
connect chatgpt|claude|phone|github   the vendor's own sign-in, in this window
open                     the chief in the browser
start                    the background programs, until they are asked to stop
stop                     stop them and close our windows; 3: something is still running
remove                   stop and unregister everything; settings and memory stay
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import getpass
import json
import os
import subprocess
import sys
import time
import webbrowser
from functools import partial
from pathlib import Path

from ai_workbench import vendors
from ai_workbench.filelock import locked
from ai_workbench.setup import answers, phone, render, server, service, steps
from ai_workbench.setup.layout import Layout, default_root
from ai_workbench.voice import ear

RUNNING = 3  # the Windows installer waits for the owner then; any other failure it repairs


def _after_logout() -> None:
    if service.stops_at_logout():
        print(
            f"還差一步，不然登出後背景程式會停：sudo loginctl enable-linger {getpass.getuser()}",
            flush=True,
        )


def _elsewhere(at: Layout, url: str) -> None:
    panel = server.load(at)["panel_port"] or server.choose_ports()["panel_port"]
    port = url.rsplit(":", 1)[1].split("/")[0]
    print(
        f"設定頁：{url}\n\n這台電腦沒有螢幕的話，在你自己的電腦上執行下面這行，"
        f"留著它，再用瀏覽器打開上面的網址：\n"
        f"  ssh -L {port}:127.0.0.1:{port} -L {panel}:127.0.0.1:{panel} <這台電腦>\n\n"
        "之後要在自己的電腦上打開總管，也是用這一行。設定完按 Ctrl+C 結束，背景程式會繼續跑。",
        flush=True,
    )


def _apply(at: Layout, given: dict) -> int:
    def report(step: steps.Step, state: str) -> None:
        print(f"{'✓' if state == 'done' else '…'} {step.title}", flush=True)

    with locked(at.state / "setup" / "apply", 1.0):
        a = server.prepare(at, given)
        found, new = server.learn_phone(a)
        if a["phone"] and found.state != "ready":
            print("  手機還沒連好：先執行 connect phone，再 apply 一次", flush=True)
        if a["github"]:
            signed, name = server.learn_github()
            new |= name
            if signed != "yes":
                print("  GitHub 還沒登入：先執行 connect github，再 apply 一次", flush=True)
        a = server.prepare(at, new)
        c = steps.Ctx(at, a, say=lambda text: print(f"  {text}", flush=True))
        worked = steps.apply(c, report=report)
    print(f"完成，這次做了 {worked} 步")
    _after_logout()
    return 0


def _connect(at: Layout, vendor: str) -> int:
    os.environ.update(steps.environment(at))
    if vendor == "phone":
        exe = phone.program()
        if not exe:
            raise steps.SetupError("還沒有 Tailscale：https://tailscale.com/download")
        return subprocess.call(phone.sign_in(exe))  # noqa: S603
    if vendor == "github":
        exe = render.github()
        if not exe:
            raise steps.SetupError("還沒有 GitHub CLI：https://cli.github.com")
        cmd = [exe, "auth", "login", "--web", "--hostname", "github.com", "--git-protocol", "https"]
        return subprocess.call(cmd)  # noqa: S603
    cmd = list(vendors.resolve()[vendor].login)
    if cmd[0] == "openclaw":  # never a bare one: it would sign in to somebody's own OpenClaw
        cmd[0] = str(at.openclaw)
    elif found := steps.claude(at):
        cmd[0] = found
    print("接下來是官方的登入。瀏覽器會打開，照畫面做完再回來。\n", flush=True)
    code = subprocess.call(cmd)  # noqa: S603 - the vendor's own command
    if code and sys.stdin and sys.stdin.isatty():  # otherwise the window is gone with the reason
        input("\n沒有登入成功。看完上面的訊息後按 Enter 關閉，回設定頁再按一次「登入」。")
    return code


def _stop(at: Layout) -> bool:
    """The windows first: an open setup page could start the others again."""
    closed = service.close_windows(at)
    return service.stop(at) and ear.stop(at.voice) and closed


def _remove(at: Layout) -> int:
    os.environ.update(steps.environment(at))
    service.clear_autostart()
    stopped = _stop(at)
    if stopped:
        steps.Ctx(at, {}).forget("running")
    with contextlib.suppress(steps.SetupError, ValueError, OSError):  # all else is done by now
        server.learn_phone(server.load(at) | {"phone": False})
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
    page = sub.add_parser("wizard")
    page.add_argument("--no-browser", action="store_true")
    page.add_argument("--port", type=int, default=0, help="0: any that is free")
    sub.add_parser("connect").add_argument(
        "vendor", choices=["chatgpt", "claude", "phone", "github"]
    )
    sub.add_parser("open")
    sub.add_parser("start")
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
        if args.command == "wizard":
            if server.has_screen() and not args.no_browser:
                server.wizard(at, webbrowser.open, port=args.port)
                return 0
            # it takes a while to get there from another computer
            server.wizard(
                at, partial(_elsewhere, at), idle_s=3600, port=args.port or steps.PAGE_PORT
            )
            print("設定頁關了。要再打開，就再執行一次", flush=True)
            _after_logout()
            return 0
        if args.command == "connect":
            with service.window(at):
                return _connect(at, args.vendor)
        if args.command == "open":
            port = server.load(at)["panel_port"]
            if port and service.running(at):
                system, end = steps.RealSystem(), time.monotonic() + 30
                url = f"http://127.0.0.1:{port}/"
                while not system.http_get(url, 5).status and time.monotonic() < end:
                    time.sleep(1)  # right after signing in to Windows it is still starting
                webbrowser.open(f"http://localhost:{port}/")
            else:  # not set up yet, or stopped: the setup page does both
                server.wizard(at, webbrowser.open)
            return 0
        if args.command == "start":
            os.environ.update(steps.environment(at))
            keep = service.end_together()  # noqa: F841
            return 0 if service.serve(at, sys.executable) else 1
        if args.command == "stop":
            return 0 if _stop(at) else RUNNING
        return _remove(at)
    except TimeoutError:
        print("設定程式已經在跑了", file=sys.stderr)
    except (steps.SetupError, ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
