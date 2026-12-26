"""Checks cards against a real OpenClaw install: a card's own short conversation (#63, ADR 0027).

    python scripts/e2e_cards.py --openclaw <install folder>/openclaw.mjs [--node NODE]

A second Gateway on a free port with a temporary state folder, the card-page plugin and a
fake model: no real model is called, no quota is spent, and the owner's OpenClaw is not
touched. Run it before every OpenClaw update.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
from zoneinfo import ZoneInfo

from e2e_panel_chat import FULL, Phone, Slow, message
from e2e_per_turn import Lab, seconds

from ai_workbench.panel import chat, find, server
from ai_workbench.secretary import cards
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

PLUGIN = Path(__file__).parents[1] / "plugins" / "card-page"
OLD = "以前聊過的事。" * 1700  # 11,900 characters


class Model(Slow):
    gap_s = 0.05
    turns: list[tuple[float, float]] = []  # noqa: RUF012 - one per run of this script

    def do_POST(self):  # noqa: N802
        start = time.monotonic()
        super().do_POST()
        self.turns.append((start, time.monotonic()))


class Cards(Phone):
    """The phone, with one picture for each conversation in the chat."""

    def __init__(self, port: int) -> None:
        self.pictures: dict[str, dict] = {}
        super().__init__(port)

    def heard(self, kind: str, data: dict) -> None:
        if kind == "talk":
            self.talk = self.pictures[data.get("card", "")] = data

    def say(self, text: str, card: str = "") -> tuple[int, str]:
        there = self.pictures.get(card, {})
        return self.post("send", message(text, there.get("session", "")) | {"card": card})

    def rows(self, card: str, who: str) -> list[str]:
        return [
            m["text"] for m in self.pictures.get(card, {}).get("messages", []) if m["who"] == who
        ]

    def done(self, card: str, answers: int) -> bool:
        return self.until(
            lambda: len(self.rows(card, "them")) >= answers and not self.pictures[card]["busy"]
        )


def checks(port: int, cfg: SecretaryConfig):
    """Yields (what must hold, whether it did, detail)."""
    store = CommitmentStore(cfg.commitments_file)
    now = datetime.now(ZoneInfo(cfg.timezone))
    a, b = store.add("找台中的房子", now).id, store.add("報稅", now).id
    store.write_page(a, now, decided="要能養貓")
    p = Cards(port)
    p.until(lambda: "" in p.pictures)
    for n in range(3):
        p.say(f"{n}{OLD}")
        p.done("", n + 1)
    p.say("主對話的問題")
    p.done("", 4)
    whole = len(Model.heard)

    got = p.say("有看到合適的嗎", a)
    yield "a card's first message is taken", got == (200, ""), str(got)
    yield "it joins the chat by itself", p.done(a, 1), str(p.rows(a, "them"))
    heard, small = Model.heard, len(Model.heard)
    yield (
        "the model gets the page and none of the old talk",
        ("要能養貓" in heard and "以前聊過" not in heard),
        f"{small} characters instead of {whole}",
    )
    mine = p.rows(a, "me")
    yield "the page is not in what the owner sees", mine == ["有看到合適的嗎"], str(mine)
    yield (
        "nothing of it in the owner's own conversation",
        ("有看到合適的嗎" not in p.rows("", "me")),
        "",
    )

    p.say("再說一次", a)
    p.done(a, 2)
    yield (
        "one page while it stays the same, however many turns",
        Model.heard.count("<card-page>") == 1,
        "",
    )
    store.write_page(a, now, stands="看了三間")
    p.say("現在呢", a)
    p.done(a, 3)
    # OpenClaw leaves the first instructions as they were and puts the new ones after the
    # talk, so the vendor's cache of what came before still counts.
    last = Model.heard.rsplit("<card-page>", 1)[-1]
    yield "the last page the model reads is the changed one", "看了三間" in last, ""

    Model.gap_s = 0.5
    Model.turns.clear()
    p.say("慢慢說", a)
    p.say("稅單在哪", b)
    p.done(b, 1), p.done(a, 4)
    (s1, e1), (s2, e2) = sorted(Model.turns)[:2]
    yield "two cards are answered at the same time", s2 < e1, f"{min(e1, e2) - s2:.1f} s together"
    whole_answers = p.rows(a, "them")[-1] == FULL and p.rows(b, "them") == [FULL]
    yield "each answer whole, in its own place", whole_answers, ""

    p.say("停這個", a)
    p.say("這個繼續", b)
    p.until(lambda: p.pictures[a]["run"] and p.pictures[b]["busy"])
    p.post("stop", {"card": a, "run": p.pictures[a]["run"]})
    p.until(lambda: not p.pictures[a]["busy"])
    p.until(lambda: len(p.rows(b, "them")) >= 2 and not p.pictures[b]["busy"])
    ends = [p.pictures[card]["messages"][-1]["text"] for card in (a, b)]  # or the question
    used = chat.spent(cfg, a)
    yield "OpenClaw counts what a card used", bool(used and used["answers"] >= 2), str(used)
    hits = find.find(cfg, {"text": "上次看到合適的那間"})
    ours = [x for x in hits["found"] if x["card"] == a and "合適" in x["text"]]
    p.say("合適", b)  # the word alone hides nothing
    p.until(lambda: "合適" in p.rows(b, "me") and not p.pictures[b]["busy"])
    alone = [x["text"] for x in find.find(cfg, {"text": "合適"})["found"]]
    yield (
        "a word alone hides no sentence with it",
        {"合適", "有看到合適的嗎"} <= {*alone},
        str(alone),
    )
    yield "what was said is found again, also in other words", bool(ours), str(hits)[:300]
    x = ours[0] if ours else {"card": a, "id": "x", "session": "x"}
    near = find.around(cfg, {k: x[k] for k in ("card", "id", "session")})
    now = find.around(cfg, {"card": x["card"], "id": x["id"], "session": ""})
    there = [x["id"] in [m["id"] for m in at["messages"]] for at in (near, now)]
    yield "and opened where it was said, also as the phone knows it", all(there), str(there)
    yield "stopping one leaves the other", ends[0] != FULL and ends[1] == FULL, str(ends)
    p.leave()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--openclaw", required=True, help="openclaw.mjs of the version to test")
    p.add_argument("--node", default=shutil.which("node"), help="node that OpenClaw needs")
    p.add_argument("--start-wait", type=seconds, default=300, metavar="S")
    args = p.parse_args()
    model = ThreadingHTTPServer(("127.0.0.1", 0), Model)
    threading.Thread(target=model.serve_forever, daemon=True).start()
    failed = 0
    with tempfile.TemporaryDirectory(prefix="cards-", ignore_cleanup_errors=True) as tmp:
        lab = Lab(args.node, args.openclaw, Path(tmp))
        cfg = SecretaryConfig(
            panel_chat=True, panel_cards=True, openclaw_config=str(lab.config),
            commitments_file=str(Path(tmp) / "list" / "commitments.jsonl"),
        )  # fmt: skip
        try:
            lab.write_config(model.server_address[1])
            lab.cli("plugins", "install", str(PLUGIN), "--force", "--accept-capabilities")
            data = json.loads(lab.config.read_text(encoding="utf-8"))
            data["plugins"]["entries"]["card-page"] = {
                "enabled": True,
                "hooks": {"allowConversationAccess": True, "allowPromptModification": True},
                "config": {"cardsFile": str(cards.file(cfg))},
            }
            lab.config.write_text(json.dumps(data), encoding="utf-8")
            lab.start(args.start_wait)
            site = server.make(cfg, 0)
            threading.Thread(target=site.serve_forever, daemon=True).start()
            for name, ok, detail in checks(site.server_address[1], cfg):
                failed += not ok
                print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)
        finally:
            if lab.gateway:
                lab.gateway.kill()
                lab.gateway.wait()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
