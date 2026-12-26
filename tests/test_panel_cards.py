"""A card's own conversation, shown in the one chat (#63, ADR 0027)."""

import http.client
import json
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fake_gateway import FakeGateway

from ai_workbench.panel import chat, server, tasks, view
from ai_workbench.secretary import cards, cli
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.prep import DecisionStore

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("Asia/Taipei"))
MAIN = "agent:main:main"
NODE = shutil.which("node")


@pytest.fixture
def gw():
    fake = FakeGateway()
    fake.answers["chat.history"] = {"sessionId": "s1", "messages": []}
    yield fake
    fake.close()


@pytest.fixture
def cfg(gw, tmp_path):
    path = tmp_path / "openclaw.json"
    path.write_text(json.dumps({"gateway": {"port": gw.port, "auth": {"token": "t"}}}), "utf-8")
    return SecretaryConfig(
        openclaw_config=str(path), panel_chat=True, panel_cards=True,
        commitments_file=str(tmp_path / "commitments.jsonl"),
    )  # fmt: skip


@pytest.fixture
def store(cfg):
    return CommitmentStore(cfg.commitments_file)


def msg(**over):
    return {"id": "0f" * 16, "text": "嗨", "session": ""} | over


def sessions(cfg):
    return json.loads(cards.file(cfg).read_text(encoding="utf-8"))


def test_a_message_about_a_card_goes_to_its_own_conversation_with_its_page_ready(gw, cfg, store):
    cid = store.add("找房子", NOW, space=store.open_space("搬家").id).id
    store.write_page(cid, NOW, decided="要能養貓")
    seen = []
    gw.answers["chat.send"] = lambda p: seen.append((p["sessionKey"], sessions(cfg))) or {}
    chat.send(cfg, msg(card=cid))
    key, there = seen[0]  # the page was there before the message went out
    assert key == f"agent:main:card-{cid.lower()}"
    assert there[key]["title"] == "找房子" and there[key]["space"] == "搬家"
    assert "要能養貓" in there[key]["page"]
    store.write_page(cid, NOW, stands="看了三間")
    chat.send(cfg, msg(card=cid))
    assert "看了三間" in seen[1][1][key]["page"]
    chat.send(cfg, msg())
    assert seen[2][0] == MAIN


@pytest.mark.parametrize("card", ["../x", "main", "C1225-1:x", 5, None, ["C1225-1"], "c1225-1"])
def test_only_a_card_can_be_named(gw, cfg, card):
    with pytest.raises(chat.ChatError, match="bad"):
        chat.send(cfg, msg(card=card))
    with pytest.raises(chat.ChatError, match="bad"):
        chat.stop(cfg, {"card": card})
    assert not gw.calls


def test_unknown_card_switched_off_or_unreadable_list_sends_nothing(gw, cfg, store):
    with pytest.raises(chat.ChatError, match="nocard"):
        chat.send(cfg, msg(card="C1225-9"))
    cid = store.add("一件", NOW).id
    off = SecretaryConfig(**{**cfg.__dict__, "panel_cards": False})
    with pytest.raises(chat.ChatError, match="nocard"):
        chat.send(off, msg(card=cid))
    store.path.write_text("{", encoding="utf-8")
    with pytest.raises(chat.ChatError, match="broken"):
        chat.send(cfg, msg(card=cid))
    assert not gw.calls


def test_the_chat_is_the_owners_conversation_and_those_of_its_cards(gw, cfg, store):
    a, b, quiet = (store.add(t, NOW).id for t in "甲乙丙")
    cards.note(cfg, a, NOW)

    def history(p):
        return {"sessionId": p["sessionKey"][-9:], "messages": []}

    gw.answers["chat.history"] = history
    it = chat.follow(cfg)
    try:
        assert [next(it)[1].get("card", "") for _ in range(2)] == ["", a]
        gw.event("chat", sessionKey=cards.key(cfg, quiet), runId="x", state="error")
        gw.event("chat", sessionKey=cards.key(cfg, a), runId="r", state="delta",
                 deltaText="好", message={"content": "好"})  # fmt: skip
        assert next(it) == ("say", {"run": "r", "add": "好", "anew": True, "card": a})
        gw.event("chat", sessionKey=MAIN, runId="q", state="delta",
                 deltaText="嗯", message={"content": "嗯"})  # fmt: skip
        assert next(it) == ("say", {"run": "q", "add": "嗯", "anew": True})
        cards.note(cfg, b, NOW)  # talked about for the first time while the chat is open
        start = time.monotonic()
        kind, picture = next(it)
        assert (kind, picture["card"]) == ("talk", b)
        assert time.monotonic() - start < 3
    finally:
        it.close()


def test_the_chat_stays_small_and_a_broken_file_is_made_again(cfg, store):
    ids = [store.add(str(n), NOW).id for n in range(cards.SHOWN + 5)]
    for n, cid in enumerate(ids):
        cards.note(cfg, cid, NOW + timedelta(minutes=n))
    assert [*cards.talked(cfg)] == ids[::-1][: cards.SHOWN]
    for broken in ("{", "[]", '{"k": {"card": 5}}', '{"k": null}'):
        cards.file(cfg).write_text(broken, encoding="utf-8")
        assert not cards.talked(cfg)
        cards.note(cfg, ids[0], NOW)
        assert [*cards.talked(cfg)] == [ids[0]]


def test_without_cards_the_chat_never_looks_for_them(gw, cfg, store):
    cards.note(cfg, store.add("一件", NOW).id, NOW)
    off = SecretaryConfig(**{**cfg.__dict__, "panel_cards": False})
    it = chat.follow(off)
    next(it)
    it.close()
    assert [p["key"] for m, p in gw.calls if m == "sessions.messages.subscribe"] == [MAIN]


def test_a_turn_that_waited_reads_the_page_as_it_is_then(cfg, store, tmp_path):
    cid = store.add("找房子", NOW).id
    key = cards.note(cfg, cid, NOW)
    toml = tmp_path / "secretary.toml"
    toml.write_text(f"[paths]\ncommitments_file = {json.dumps(cfg.commitments_file)}\n", "utf-8")
    talked = sessions(cfg)[key]["talked"]
    assert cli.main(["--config", str(toml), "commit", "page", cid, "--decided", "改成乙案"]) == 0
    assert "改成乙案" in sessions(cfg)[key]["page"] and sessions(cfg)[key]["talked"] == talked
    assert cli.main(["--config", str(toml), "space", "open", "搬家"]) == 0
    assert cli.main(["--config", str(toml), "commit", "move", cid, "--space", "S1"]) == 0
    assert sessions(cfg)[key]["space"] == "搬家"
    before = sessions(cfg)[key]["page"]
    tasks.change(cfg, {"op": "due", "id": cid, "due": "2026-12-30T10:00:00+08:00"}, NOW)
    assert sessions(cfg)[key]["page"] != before
    cards.file(cfg).unlink()
    tasks.change(cfg, {"op": "done", "id": cid}, NOW)
    assert not cards.file(cfg).exists()  # nothing was talked about


def test_a_busy_or_unreadable_file_costs_no_card(cfg, store, monkeypatch):
    a, b = (store.add(t, NOW).id for t in "甲乙")
    cards.note(cfg, a, NOW)
    real, tries = cards.os.replace, []

    def held(*names):  # Windows, while a reader has the file open
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError
        real(*names)

    monkeypatch.setattr(cards.os, "replace", held)
    cards.note(cfg, b, NOW + timedelta(minutes=1))
    assert [*cards.talked(cfg)] == [b, a]

    def refused(*_a, **_k):
        raise PermissionError

    monkeypatch.setattr(cards.Path, "read_text", refused)
    with pytest.raises(PermissionError):
        cards.note(cfg, a, NOW)
    monkeypatch.undo()
    assert [*cards.talked(cfg)] == [b, a]


def test_a_card_that_is_refused_leaves_the_rest_of_the_chat_alone(gw, cfg, store):
    cid = store.add("一件", NOW).id
    cards.note(cfg, cid, NOW)

    def history(p):
        if p["sessionKey"] != MAIN:
            return {"error": {"code": "UNAVAILABLE", "message": "no"}}
        return {"sessionId": "s1", "messages": []}

    gw.answers["chat.history"] = history
    it = chat.follow(cfg)
    try:
        assert next(it)[0] == "talk"
        gw.event("chat", sessionKey=MAIN, runId="q", state="delta",
                 deltaText="嗯", message={"content": "嗯"})  # fmt: skip
        assert next(it) == ("say", {"run": "q", "add": "嗯", "anew": True})
    finally:
        it.close()


def test_a_project_has_a_conversation_of_its_own(gw, cfg, store):
    sid = store.open_space("搬家").id
    ids = [store.add(f"事{n}", NOW, space=sid).id for n in range(25)]
    store.add("別的", NOW)
    store.done(ids[24], NOW)
    store.write_page(ids[23], NOW, stands="看了三間")
    seen = []
    gw.answers["chat.send"] = lambda p: seen.append(p["sessionKey"]) or {}
    chat.send(cfg, msg(card=sid))
    assert seen == ["agent:main:card-s1"]
    row = sessions(cfg)[seen[0]]
    assert (row["title"], row["space"], row["space_id"]) == ("搬家", "搬家", sid)
    lines = row["page"].split("\n")
    assert lines[0].endswith("（S1）：搬家") and lines[-1] == "（更早的還有 4 件）"
    assert f"- {ids[23]} 事23。目前：看了三間" in lines and len(lines) == 23
    assert "別的" not in row["page"]
    store.close_space(sid)
    with pytest.raises(chat.ChatError, match="nocard"):
        chat.send(cfg, msg(card=sid))
    cards.refresh(cfg)
    assert sid in cards.talked(cfg)  # what was said there stays in the chat


def test_pictures_name_the_card_only_for_a_page_that_asks(gw, cfg, store):
    cid = store.add("找房子", NOW, space=store.open_space("搬家").id).id
    cards.note(cfg, cid, NOW)
    it = chat.follow(cfg)
    first, second = next(it)[1], next(it)[1]
    it.close()
    assert first["cards"] == [cid] and "card" not in first
    assert (second["card"], second["title"], second["space"]) == (cid, "找房子", "S1")
    it = chat.follow(cfg, with_cards=False)  # a page kept from before there were cards
    assert "cards" not in next(it)[1]
    it.close()
    keys = [p["key"] for m, p in gw.calls if m == "sessions.messages.subscribe"]
    assert keys == [MAIN, cards.key(cfg, cid), MAIN]


def test_a_new_thing_can_go_into_a_project(cfg, store):
    sid = store.open_space("搬家").id
    new = {"op": "add", "text": "找搬家公司", "key": "0f" * 16}
    cid = tasks.change(cfg, new | {"space": sid}, NOW)["id"]
    assert store.all()[cid].space == sid
    for space, why in (("S9", "gone"), (5, "bad")):
        with pytest.raises(chat.ChatError, match=why):
            tasks.change(cfg, new | {"space": space, "key": "0e" * 16}, NOW)


def test_a_decision_about_a_card_ends_on_its_page(cfg, store, tmp_path):
    cid = store.add("找房子", NOW).id
    key = cards.note(cfg, cid, NOW)
    toml = tmp_path / "secretary.toml"
    where = {"commitments_file": cfg.commitments_file, "decisions_file": str(tmp_path / "d.jsonl")}
    lines = [f"{k} = {json.dumps(v)}" for k, v in where.items()]
    toml.write_text("\n".join(["[paths]", *lines]), "utf-8")

    def run(*args):
        return cli.main(["--config", str(toml), "decide", *args])

    ask = ("add", "選哪間？" + "很長" * 150, "--option", "山腳", "--option", "河邊" * 150, "--card")
    assert run(*ask, "C1111-1") == 1  # no such thing on the list
    assert run(*ask, cid) == 0
    known = view.snapshot(SecretaryConfig(**(cfg.__dict__ | where)), NOW)
    asked = known["needs"]["items"]
    assert [(n["card"], n["kind"]) for n in asked] == [(cid, "decision")]
    assert run("answer", asked[0]["id"], "2") == 0  # its words are longer than a line may be
    assert "很長：河邊河邊" in sessions(cfg)[key]["page"]


def test_an_answer_that_missed_the_page_gets_there_the_next_time(
    cfg, store, tmp_path, monkeypatch, capsys
):
    cid = store.add("找房子", NOW).id
    toml = tmp_path / "secretary.toml"
    where = {"commitments_file": cfg.commitments_file, "decisions_file": str(tmp_path / "d.jsonl")}
    toml.write_text("[paths]\n" + "\n".join(f"{k} = {json.dumps(v)}" for k, v in where.items()))

    def run(*args):
        return cli.main(["--config", str(toml), "decide", *args])

    assert run("add", "選哪間？", "--option", "山腳", "--option", "河邊", "--card", cid) == 0
    did = DecisionStore(where["decisions_file"]).open()[0].id

    def busy(*args, **kw):
        raise TimeoutError

    with monkeypatch.context() as m:
        m.setattr(CommitmentStore, "write_page", busy)
        assert run("answer", did, "2") == 1
    assert "再執行一次" in capsys.readouterr().err
    assert run("answer", did, "1") == 1  # another answer is not taken
    for _ in range(2):  # and twice the same is one line
        assert run("answer", did, "2") == 0
        assert [d.partition(" ")[2] for d in store.all()[cid].decided] == ["選哪間？：河邊"]
    for choice in "12":  # asked again, and he changed his mind twice
        assert run("add", "選哪間？", "--option", "山腳", "--option", "河邊", "--card", cid) == 0
        assert run("answer", DecisionStore(where["decisions_file"]).open()[0].id, choice) == 0
    said = [d.partition("：")[2] for d in store.all()[cid].decided]
    assert said == ["河邊", "山腳", "河邊"]


def test_a_card_tells_how_it_went(cfg, store):
    cid = store.add("找房子", NOW).id
    store.write_page(cid, NOW, stands="看了一間", decided="要能養貓")
    store.write_page(cid, NOW + timedelta(hours=1), stands="看了三間")
    store.done(cid, NOW + timedelta(hours=2))
    before = sorted(p.name for p in store.path.parent.iterdir())
    c = view.card(cfg, cid)
    assert sorted(p.name for p in store.path.parent.iterdir()) == before  # only looks
    assert [(s["kind"], s["text"]) for s in c["story"]] == [
        ("new", ""), ("decided", "要能養貓"), ("now", "看了一間"), ("now", "看了三間"),
        ("done", ""),
    ]  # fmt: skip
    assert c["status"] == "done" and view.card(cfg, "C1111-1") is None


def test_only_the_owner_reads_a_card(gw, cfg, store):
    cid = store.add("找房子", NOW).id
    site = server.make(cfg, 0)
    threading.Thread(target=site.serve_forever, daemon=True).start()

    def get(card, path="/api/card", **headers):
        con = http.client.HTTPConnection("127.0.0.1", site.server_address[1], timeout=20)
        con.request("GET", f"{path}?id={card}", headers=headers)
        res = con.getresponse()
        body = res.read()
        return res.status, json.loads(body) if body.startswith(b"{") else None

    try:
        for path in ("/api/card", "/api/card/spent"):
            assert get(cid, path, Host="evil.example")[0] == 403
            assert get(cid, path, **{"Tailscale-User-Login": "x@example.com"})[0] == 403
        for bad in ("C1111-1", "..%2Fx", ""):
            assert get(bad) == (404, {"why": "gone"})
        status, card = get(cid)
        assert (status, card["text"]) == (200, "找房子")
        gw.close()  # OpenClaw is down: the card is still there
        assert get(cid)[0] == 200 and get(cid, "/api/card/spent") == (200, None)
        cfg.panel_cards = False
        assert get(cid)[0] == 404
    finally:
        site.shutdown()
        site.server_close()


def test_what_a_card_used_comes_from_openclaw(gw, cfg, store):
    cid = store.add("找房子", NOW).id
    use = {
        "totalTokens": 52000, "cacheRead": 37000.4, "messageCounts": {"assistant": 4},
        "latency": {"avgMs": 5600},
    }  # fmt: skip
    gw.answers["sessions.usage"] = {"sessions": [{"usage": use}]}
    assert chat.spent(cfg, cid) == {"answers": 4, "tokens": 52000, "again": 37000, "seconds": 6}
    assert gw.calls[-1][1]["key"] == cards.key(cfg, cid)
    for odd in ({}, {"sessions": []}, {"sessions": [{"usage": None}]}, {"error": {"code": "NO"}}):
        gw.answers["sessions.usage"] = odd
        assert chat.spent(cfg, cid) is None


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_plugin_unit_tests():
    script = Path(__file__).with_name("card_page.test.mjs")
    r = subprocess.run([NODE, "--test", str(script)], capture_output=True, timeout=60)
    assert r.returncode == 0, (r.stdout + r.stderr).decode(errors="replace")
