"""``python -m ai_workbench.scopes``: set up and check private/general separation.

    render GENERAL_WS PRIVATE_WS [--local-model ollama/qwen3:8b]   settings to merge
    audit [--openclaw openclaw.cmd | --from-json FILE] [--local-only]   check live config
    scan GENERAL_WS                                           list notes that look private
    move FILE LINE PRIVATE_WS                                 move one note to private

Exit codes: 0 fine, 1 errors found (audit) or notes found (scan).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

from ai_workbench.scopes.audit import audit
from ai_workbench.scopes.notes import move, scan
from ai_workbench.scopes.render import render

LABELS = {
    "health": "健康",
    "relationships": "感情與家庭",
    "money": "金錢",
    "identity": "身分資料",
    "sign_in": "登入資料",
    "legal": "法律",
}


def _live_config(openclaw: str) -> dict:
    cfg = {}
    for key in ("agents", "tools", "memory"):
        res = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [openclaw, "config", "get", key, "--json"],
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
        out = res.stdout
        data = json.loads(out[out.find("{") :]) if "{" in out else {}
        if isinstance(data, dict) and data.get("ok") is False:
            data = {}
        cfg[key] = data
    return cfg


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m ai_workbench.scopes")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("render")
    r.add_argument("general_ws")
    r.add_argument("private_ws")
    r.add_argument("--local-model", help="e.g. ollama/qwen3:8b: private stays on the laptop")
    r.add_argument("--embedding-model", default="nomic-embed-text")
    a = sub.add_parser("audit")
    a.add_argument("--openclaw", default="openclaw")
    a.add_argument("--from-json")
    a.add_argument("--general", default="main")
    a.add_argument("--private", default="private")
    a.add_argument("--local-only", action="store_true", help="private must stay on the laptop")
    s = sub.add_parser("scan")
    s.add_argument("general_ws")
    m = sub.add_parser("move")
    m.add_argument("file")
    m.add_argument("line", type=int)
    m.add_argument("private_ws")
    args = p.parse_args(argv)

    if args.cmd == "render":
        cfg = render(args.general_ws, args.private_ws, args.local_model, args.embedding_model)
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "audit":
        if args.from_json:
            cfg = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        else:
            cfg = _live_config(args.openclaw)
        findings = audit(cfg, args.general, args.private, args.local_only)
        for f in findings:
            print(f.line())
        if not findings:
            print("一般與私密分開：沒有發現洩漏路徑")
        return 1 if any(f.level == "error" for f in findings) else 0
    if args.cmd == "scan":
        notes = scan(Path(args.general_ws))
        for n in notes:
            cats = "、".join(LABELS.get(c, c) for c in sorted(n.categories))
            print(f"{n.file}:{n.line_no}（{cats}）{n.text.strip()}")
        return 1 if notes else 0
    target = move(Path(args.file), args.line, Path(args.private_ws), date.today())
    print(f"已移到 {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
