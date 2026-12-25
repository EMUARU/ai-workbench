"""What OpenClaw's own memory finds for evals/facts: the other side of the comparison.

    python scripts/eval_facts_default.py --openclaw path/to/openclaw.mjs
        [--tokenizer trigram] [--ask name]

Writes the facts as daily notes, the way OpenClaw's own instructions tell the agent to
(the old value on an earlier day, the new one later), indexes them with the laptop's
settings (keyword search) and asks each question that needs a fact. No model is called.

``message``: the owner's words as they are. ``name``: the best keyword anyone could pick,
the name of the fact itself.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from queue import SimpleQueue

DATA = Path(__file__).parents[1] / "evals" / "facts"
WORKERS = 4


def notes(facts: list[dict], folder: Path) -> None:
    """Three months of daily notes; what changed is there twice, as it was and as it is."""
    folder.mkdir(parents=True)
    days: dict[int, list[str]] = {}
    for i, fact in enumerate(facts):
        if fact["old"]:
            days.setdefault(i % 45, []).append(fact["old"])
        days.setdefault(45 + i % 45, []).append(fact["text"])
    for day, lines in days.items():
        name = (date(2026, 9, 27) + timedelta(days=day)).isoformat()
        body = "\n".join(f"- {line}" for line in lines)
        (folder / f"{name}.md").write_text(f"# {name}\n\n{body}\n", encoding="utf-8")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True)
    p.add_argument("--node", default=shutil.which("node"))
    p.add_argument("--tokenizer", default="unicode61", choices=["unicode61", "trigram"])
    p.add_argument("--ask", choices=["message", "name"], help="only one of the two")
    args = p.parse_args()
    facts = json.loads((DATA / "facts.json").read_text(encoding="utf-8"))
    asked = json.loads((DATA / "questions.json").read_text(encoding="utf-8"))
    by_name = {f["name"]: f for f in facts}
    asks = [(q["message"], q["needs"][0]) for q in asked if q["kind"] == "ask"]
    with tempfile.TemporaryDirectory(prefix="memory-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        notes(facts, root / "ws" / "memory")
        search = {"provider": "none", "store": {"fts": {"tokenizer": args.tokenizer}}}
        config = {
            "gateway": {"mode": "local"},
            "agents": {
                "ownership": "explicit",
                "defaults": {"systemAgent": {"agentId": "main"}, "skipBootstrap": True},
                "entries": {"main": {"workspace": str(root / "ws"), "memory": {"search": search}}},
            },
        }
        (root / "openclaw.json").write_text(json.dumps(config), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("OPENCLAW_")} | {
            "OPENCLAW_CONFIG_PATH": str(root / "openclaw.json"),
            **{k: str(root) for k in ("HOME", "USERPROFILE", "LOCALAPPDATA", "APPDATA")},
        }

        def cli(*words: str, state: str = "state") -> str:
            return subprocess.run(  # noqa: S603
                [args.node, args.openclaw, "memory", *words],
                env=env | {"OPENCLAW_STATE_DIR": str(root / state)},
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=120,
                check=True,
            ).stdout

        cli("index", "--force")

        # OpenClaw's command line locks its state folder, so each worker gets a copy.
        states: SimpleQueue[str] = SimpleQueue()
        for i in range(WORKERS):
            shutil.copytree(root / "state", root / f"state{i}")
            states.put(f"state{i}")

        def hits(words: str) -> list[dict]:
            state = states.get()
            try:
                out = cli("search", words, "--json", state=state)
            finally:
                states.put(state)
            return json.JSONDecoder().raw_decode(out[out.index("{") :])[0]["results"]

        for how in [args.ask] if args.ask else ("message", "name"):
            queries = [message if how == "message" else name for message, name in asks]
            with ThreadPoolExecutor(WORKERS) as pool:
                found = list(pool.map(hits, queries))
            right = stale = chars = 0
            for (_, name), results in zip(asks, found, strict=True):
                text = "\n".join(r["snippet"] for r in results)
                chars += len(text)
                right += by_name[name]["text"] in text
                stale += bool(by_name[name]["old"]) and by_name[name]["old"] in text
            print(
                f"{args.tokenizer} {how}: {right}/{len(asks)} found, "
                f"{stale} with the old value too, {chars / len(asks):.0f} characters each",
                flush=True,
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
