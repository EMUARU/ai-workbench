"""``python -m ai_workbench.scopes``: set up and check private/general separation.

    render GENERAL_WS PRIVATE_WS [--local-model ollama/qwen3:8b]   settings to merge
    audit [--openclaw openclaw.cmd | --from-json FILE] [--local-only]   check live config
    scan GENERAL_WS                                           list notes that look private
    move FILE LINE [LINE ...] --to PRIVATE_WS [--force]      move notes to private

Exit codes: 0 fine, 1 errors found (audit) or notes found (scan).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

from ai_workbench.scopes.audit import audit
from ai_workbench.scopes.notes import move, scan
from ai_workbench.scopes.render import render
from ai_workbench.scopes.sensitive import classify

LABELS = {
    "health": "健康",
    "relationships": "感情與家庭",
    "money": "金錢",
    "identity": "身分資料",
    "sign_in": "登入資料",
    "legal": "法律",
}


def _first_json(text: str) -> dict | None:
    """The first JSON object in CLI output that may have log lines around it."""
    decoder = json.JSONDecoder()
    for i, ch in enumerate(text):
        if ch == "{" and (i == 0 or text[i - 1] == "\n"):
            try:
                data, _ = decoder.raw_decode(text, i)
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data
    return None


def _live_config(openclaw: str) -> dict:
    """``openclaw config get`` for the sections the audit reads.

    A section that is simply not set comes back as ``{"ok": false, ...}``; that is
    treated as empty. Any other failure raises, so the audit never passes on no data.
    """
    cfg = {}
    for key in ("agents", "tools", "memory", "plugins", "session"):
        res = subprocess.run(  # noqa: S603 - fixed argv, no shell
            [openclaw, "config", "get", key, "--json"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            check=False,
        )
        data = _first_json(res.stdout)
        if data is None:
            raise RuntimeError(f"openclaw config get {key}: no JSON (exit {res.returncode})")
        if data.get("ok") is False:
            if key == "agents":
                why = data.get("error") or data.get("message") or res.stderr.strip()[:200]
                raise RuntimeError(f"openclaw config get agents 失敗：{why or '沒有說明'}")
            data = {}
        cfg[key] = data
    return cfg


def main(argv: list[str] | None = None) -> int:
    # a Japanese/Chinese-locale Windows console (cp932/cp950) can't print every
    # character a note may hold; replace instead of crashing
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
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
    a.add_argument("--secretary", help="secretary.toml, to check how long private chats stay")
    s = sub.add_parser("scan")
    s.add_argument("general_ws")
    m = sub.add_parser("move")
    m.add_argument("file")
    m.add_argument("lines", type=int, nargs="+")
    m.add_argument("--to", required=True, help="private workspace")
    m.add_argument("--force", action="store_true", help="move lines that do not look private")
    args = p.parse_args(argv)

    if args.cmd == "render":
        cfg = render(args.general_ws, args.private_ws, args.local_model, args.embedding_model)
        print(json.dumps(cfg, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "audit":
        try:
            if args.from_json:
                cfg = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
            else:
                cfg = _live_config(args.openclaw)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            print(f"[error] config: 讀不到 OpenClaw 設定（{exc}）")
            return 1
        days = None
        if args.secretary:
            try:
                # Read here: this package knows nothing of the secretary (ADR 0020).
                found = tomllib.loads(Path(args.secretary).read_text(encoding="utf-8"))
                days = found.get("private", {}).get("private_keep_days", 0)
            except (OSError, ValueError, AttributeError) as exc:
                print(f"[error] config: 讀不到祕書設定（{type(exc).__name__}）")
                return 1
        findings = audit(cfg, args.general, args.private, args.local_only, days)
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
    path = Path(args.file)
    lines = path.read_text(encoding="utf-8").splitlines()
    for n in args.lines:
        if 1 <= n <= len(lines) and not args.force and not classify(lines[n - 1]):
            print(f"第 {n} 行看起來不是私密內容：{lines[n - 1].strip()}（確定要搬就加 --force）")
            return 1
    target = move(path, args.lines, Path(args.to), date.today())
    print(f"已把 {len(set(args.lines))} 行移到 {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
