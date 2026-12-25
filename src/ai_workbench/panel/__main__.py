"""``python -m ai_workbench.panel [--config secretary.toml]``: serve the phone panel.

``--preview FILE`` writes the same page with made-up data to one HTML file instead.
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import datetime
from pathlib import Path

from ai_workbench.panel import preview, server
from ai_workbench.secretary.cli import ENV
from ai_workbench.secretary.config import load_config


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.panel")
    p.add_argument("--config", default=os.environ.get(ENV), help="secretary.toml")
    p.add_argument("--preview", metavar="FILE", help="write a sample page and stop")
    args = p.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if args.preview:
        Path(args.preview).write_text(preview.page(datetime.now().astimezone()), encoding="utf-8")
        print(f"已寫好 {args.preview}（示範資料）")
        return 0
    if not args.config:  # with defaults every record is missing, which looks like "all done"
        print(f"要指定設定檔：--config secretary.toml（或環境變數 {ENV}）", file=sys.stderr)
        return 1
    try:
        cfg = load_config(args.config)
        server.check(cfg)
    except (OSError, ValueError) as exc:
        print(f"設定檔有問題：{exc}", file=sys.stderr)
        return 1
    try:
        srv = server.make(cfg, cfg.panel_port)
    except OSError as exc:
        print(f"小窗開不起來：連接埠 {cfg.panel_port}（{type(exc).__name__}）", file=sys.stderr)
        return 1
    who = "手機（主人的 Tailscale 登入）和這台電腦" if cfg.panel_owner_login else "只有這台電腦"
    print(f"小窗開好了：http://localhost:{cfg.panel_port}/　誰打得開：{who}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
