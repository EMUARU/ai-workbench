"""The owner's list changed from the phone (#63, ADR 0026)."""

import http.client
import json
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from ai_workbench.panel import server, tasks, view
from ai_workbench.panel.chat import ChatError
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 25, 10, 0, tzinfo=ZoneInfo("Asia/Taipei"))
KEY = "0123456789abcdef0123456789abcdef"
SERVE = {"Host": "laptop.example.ts.net", "Tailscale-User-Login": "owner@example.com"}


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(
        commitments_file=str(tmp_path / "commitments.jsonl"), panel_owner_login="owner@example.com"
    )


def shown(cfg):
    return [(t["text"], t["due"]) for t in view._promises(cfg)[1]]


def test_added_done_brought_back_put_off_and_dropped(cfg):
    due = "2026-12-26T10:00:00.000Z"  # as a phone writes it
    cid = tasks.change(cfg, {"op": "add", "text": " 交\n報告 ", "due": due, "key": KEY}, NOW)["id"]
    assert shown(cfg) == [("交 報告", "2026-12-26T18:00+08:00")]
    tasks.change(cfg, {"op": "done", "id": cid}, NOW)
    assert shown(cfg) == []
    tasks.change(cfg, {"op": "reopen", "id": cid}, NOW)
    assert shown(cfg) == [("交 報告", "2026-12-26T18:00+08:00")]
    tasks.change(cfg, {"op": "due", "id": cid, "due": ""}, NOW)
    assert shown(cfg) == [("交 報告", "")]
    tasks.change(cfg, {"op": "drop", "id": cid}, NOW)
    assert shown(cfg) == []
    assert view._promises(cfg)[0]  # every event is one the page knows


def test_the_same_request_twice_changes_nothing_more(cfg):
    """A phone that did not hear the answer asks again."""
    add = {"op": "add", "text": "一件", "key": KEY}
    ids = {tasks.change(cfg, add, NOW)["id"] for _ in range(3)}
    assert len(ids) == 1 and shown(cfg) == [("一件", "")]
    for change in ({"op": "due", "due": "2026-12-27T18:00+08:00"}, {"op": "done"}):
        one = (
            tasks.change(cfg, {**change, "id": min(ids)}, NOW)
            and CommitmentStore(cfg.commitments_file).all()
        )
        tasks.change(cfg, {**change, "id": min(ids)}, NOW)
        assert CommitmentStore(cfg.commitments_file).all() == one


def test_asked_again_with_other_words_it_is_still_one_thing_with_the_newest(cfg):
    add = {"op": "add", "text": "買牛奶", "key": KEY}
    cid = tasks.change(cfg, add, NOW)["id"]
    due = "2026-12-26T18:00+08:00"
    assert tasks.change(cfg, {**add, "text": "買牛奶和蛋", "due": due}, NOW)["id"] == cid
    assert shown(cfg) == [("買牛奶和蛋", due)]
    tasks.change(cfg, {"op": "done", "id": cid}, NOW)
    tasks.change(cfg, add, NOW)  # a late repeat does not bring it back
    assert shown(cfg) == []
    with pytest.raises(ChatError, match="gone"):
        tasks.change(cfg, {"op": "due", "id": cid, "due": due}, NOW)


def test_a_last_line_without_its_end_does_not_swallow_the_next(cfg):
    CommitmentStore(cfg.commitments_file).add("舊的", NOW)
    path = Path(cfg.commitments_file)
    path.write_bytes(path.read_bytes().rstrip(b"\n"))
    tasks.change(cfg, {"op": "add", "text": "新的", "key": KEY}, NOW)
    assert [t for t, _ in shown(cfg)] == ["舊的", "新的"]


def test_the_chief_and_the_phone_at_once_lose_nothing(cfg):
    def many(n):
        for i in range(10):
            CommitmentStore(cfg.commitments_file).add(f"{n}-{i}", NOW)

    threads = [threading.Thread(target=many, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(CommitmentStore(cfg.commitments_file).all()) == 40


@pytest.mark.parametrize(
    ("body", "why"),
    [
        (None, "bad"),
        ({"op": "add", "text": "x"}, "bad"),
        ({"op": "add", "text": " \n ", "key": KEY}, "bad"),
        ({"op": "add", "text": "\ud83d", "key": KEY}, "bad"),
        ({"op": "add", "text": "x" * (tasks.MAX_TEXT + 1), "key": KEY}, "long"),
        ({"op": "add", "text": "x", "key": KEY, "due": "2026-12-26T10:00"}, "bad"),
        ({"op": "add", "text": "x", "key": KEY, "due": "0001-01-01T00:00+14:00"}, "bad"),
        ({"op": "due", "id": "C1225-1"}, "bad"),
        ({"op": "done", "id": "../x"}, "bad"),
        ({"op": "eat", "id": "C1225-1"}, "bad"),
        ({"op": "done", "id": "C1225-1"}, "gone"),
    ],
)
def test_what_makes_no_sense_changes_nothing(cfg, body, why):
    with pytest.raises(ChatError) as caught:
        tasks.change(cfg, body, NOW)
    assert caught.value.why == why
    assert not Path(cfg.commitments_file).exists()


@pytest.fixture
def ask(cfg):
    srv = server.make(cfg, 0, clock=lambda: NOW)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(body, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        std = {"X-Panel": "1", "Content-Type": "application/json"}
        if body is None:
            conn.request("GET", "/api/state")
        else:
            conn.request("POST", "/api/task", json.dumps(body).encode(), std | headers)
        res = conn.getresponse()
        return res.status, json.loads(res.read())

    yield post
    srv.shutdown()
    srv.server_close()


def test_a_change_shows_in_the_next_look_also_without_chat(cfg, ask):
    assert ask(None)[1]["promises"]["items"] == []
    status, said = ask({"op": "add", "text": "一件", "key": KEY}, **SERVE)
    assert (status, said) == (200, {"why": "", "id": "C1225-1"})
    assert [t["text"] for t in ask(None)[1]["promises"]["items"]] == ["一件"]
    assert ask({"op": "done", "id": "C9999-1"}) == (409, {"why": "gone"})


@pytest.mark.parametrize(
    "headers",
    [
        {**SERVE, "Tailscale-User-Login": "x@example.com"},
        {"Host": "evil.example"},
        {"X-Panel": "0"},
        {"Sec-Fetch-Site": "cross-site"},
    ],
)
def test_nobody_else_can_change_the_list(cfg, ask, headers):
    assert ask({"op": "add", "text": "x", "key": KEY}, **headers) == (403, {"why": "owner"})
    assert not Path(cfg.commitments_file).exists()


def test_a_broken_or_missing_list_is_said_and_left_alone(cfg, ask, tmp_path):
    for damage in ("{oops\n", "[]\n"):
        Path(cfg.commitments_file).write_text(damage, encoding="utf-8")
        assert ask({"op": "add", "text": "x", "key": KEY}) == (409, {"why": "broken"})
        assert Path(cfg.commitments_file).read_text(encoding="utf-8") == damage
    cfg.commitments_file = str(tmp_path / "typo" / "c.jsonl")
    assert ask({"op": "add", "text": "x", "key": KEY}) == (409, {"why": "broken"})
    assert not (tmp_path / "typo").exists()


def test_far_times_are_refused(cfg):
    far = (NOW + tasks.FAR + timedelta(days=1)).isoformat()
    with pytest.raises(ChatError):
        tasks.change(cfg, {"op": "add", "text": "x", "key": KEY, "due": far}, NOW)
