"""Looking at what the chief remembers, and putting it right (#63, docs/panel.md)."""

import http.client
import json
import shutil
import threading

import pytest

from ai_workbench.panel import chat, facts, server, view
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node is not installed")
LINES = """# 事實

## 家裡
- 路由器 = ASUS BE92U <!-- 也叫：wifi、分享器 | 2026-12-26 | 「路由器是 ASUS BE92U」 -->

## 專案：舊的家
- -車站 = 走路 10 分鐘 <!-- 2026-12-20 -->
"""


def settings(tmp_path, entry=None, **more):
    kept = tmp_path / "work" / "facts" / "facts.md"
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(LINES, "utf-8")
    entry = entry or {"enabled": True, "config": {"agents": {"main": {"file": str(kept)}}}}
    path = tmp_path / "openclaw.json"
    path.write_text(json.dumps({"plugins": {"entries": {"facts": entry}}}), "utf-8")
    return SecretaryConfig(
        openclaw_config=str(path), commitments_file=str(tmp_path / "commitments.jsonl"),
        **{"panel_chat": True, "panel_cards": True, **more},
    )  # fmt: skip


@pytest.fixture
def cfg(tmp_path):
    return settings(tmp_path)


def named(got, name):
    return next((f for f in got["facts"] if f["name"] == name), None)


def why(cfg, **body):
    with pytest.raises(chat.ChatError) as error:
        facts.change(cfg, body)
    return error.value.why


@needs_node
def test_every_fact_is_shown_with_the_places_it_can_go(cfg):
    CommitmentStore(cfg.commitments_file).open_space("春天的旅行")
    got = facts.listing(cfg)
    assert named(got, "路由器") == {
        "name": "路由器", "text": "ASUS BE92U", "topic": "家裡",
        "date": "2026-12-26", "also": ["wifi", "分享器"],
    }  # fmt: skip
    assert got["topics"] == ["家裡", "專案：舊的家", "專案：春天的旅行"]


@needs_node
def test_a_fact_is_moved_taken_back_removed_and_brought_back(cfg):
    was = "ASUS BE92U"
    ask = {"name": "路由器", "was": was}
    got = facts.change(cfg, {**ask, "op": "move", "topic": "專案：舊的家"})
    assert named(got, "路由器")["topic"] == "專案：舊的家"
    assert named(facts.change(cfg, {**ask, "op": "undo"}), "路由器")["topic"] == "家裡"
    assert named(facts.change(cfg, {**ask, "op": "remove"}), "路由器") is None
    back = facts.change(cfg, {"op": "undo", "name": "路由器", "was": None})
    assert named(back, "路由器")["text"] == was


@needs_node
def test_a_name_that_looks_like_an_option_is_only_a_name(cfg):
    got = facts.change(cfg, {"op": "remove", "name": "-車站", "was": "走路 10 分鐘"})
    assert [f["name"] for f in got["facts"]] == ["路由器"]


@needs_node
def test_nothing_happens_when_the_owner_saw_something_else(cfg):
    assert why(cfg, op="remove", name="路由器", was="舊的") == "changed"
    assert why(cfg, op="undo", name="路由器", was=None) == "changed"
    assert why(cfg, op="undo", name="路由器", was="ASUS BE92U") == "nothing"
    assert why(cfg, op="move", name="路由器", was="ASUS BE92U", topic="沒有的") == "bad"
    assert named(facts.listing(cfg), "路由器")["topic"] == "家裡"


@pytest.mark.parametrize(
    "body",
    [
        {}, {"op": "list", "name": "a"}, {"op": "remove"}, {"op": "remove", "name": ["a"]},
        {"op": "remove", "name": ""}, {"op": "remove", "name": "a\nb"},
        {"op": "remove", "name": "a\0"}, {"op": "remove", "name": "a", "was": 3},
    ],
)  # fmt: skip
def test_odd_requests_are_refused(cfg, body):
    assert why(cfg, **body) == "bad"


@pytest.mark.parametrize(
    "entry",
    [
        {"enabled": False, "config": {"agents": {"main": {"file": "/x/facts.md"}}}},
        {"enabled": True, "config": {"agents": {"main": {"file": "/x/f.md", "private": True}}}},
        {"enabled": True, "config": {"agents": {"private": {"file": "/x/facts.md"}}}},
        {"enabled": True, "config": {"agents": {"main": {"file": "facts.md"}}}},
        {"enabled": True},
        [],
    ],
)
def test_without_facts_of_its_own_chat_nothing_is_offered(tmp_path, entry):
    cfg = settings(tmp_path, entry or ["odd"])
    assert facts.file(cfg) is None
    assert not facts.offered(cfg)
    with pytest.raises(chat.ChatError, match="nofacts"):
        facts.listing(cfg)


def test_the_private_agent_is_never_shown(tmp_path):
    entry = {"enabled": True, "config": {"agents": {"private": {"file": "/x/facts.md"}}}}
    cfg = settings(tmp_path, entry, panel_chat_session="agent:private:main")
    assert facts.file(cfg) is None


@needs_node
def test_the_page_is_told_whether_there_is_something_to_show(cfg, tmp_path):
    from datetime import UTC, datetime

    now = datetime(2026, 12, 26, 12, tzinfo=UTC)
    assert view.snapshot(cfg, now)["facts"] is True
    assert view.snapshot(settings(tmp_path, panel_chat=False), now)["facts"] is False


def test_a_command_that_fails_says_so(cfg, monkeypatch, tmp_path):
    monkeypatch.setattr(facts.shutil, "which", lambda _: "/no/such/node")
    with pytest.raises(chat.ChatError, match="broken"):
        facts.listing(cfg)


@needs_node
def test_only_the_owners_own_page_can_look_or_change(cfg):
    cfg.panel_owner = "me@example.com"
    site = server.make(cfg, 0)
    threading.Thread(target=site.serve_forever, daemon=True).start()

    def post(path, body, **headers):
        con = http.client.HTTPConnection("127.0.0.1", site.server_address[1], timeout=20)
        std = {"X-Panel": "1", "Content-Type": "application/json"}
        con.request("POST", path, json.dumps(body).encode(), std | headers)
        res = con.getresponse()
        return res.status, json.loads(res.read())

    remove = {"op": "remove", "name": "路由器", "was": "ASUS BE92U"}
    try:
        for headers in (
            {"Host": "evil.example"}, {"X-Panel": "0"}, {"Sec-Fetch-Site": "cross-site"},
            {"Host": "x.ts.net", "Tailscale-User-Login": "x@example.com"},
        ):  # fmt: skip
            for path, body in (("/api/facts", {}), ("/api/fact", remove)):
                status, got = post(path, body, **headers)
                assert status == 403 and "facts" not in got
        status, got = post("/api/facts", {})
        assert status == 200 and got["why"] == "" and named(got, "路由器")
        assert post("/api/fact", {**remove, "was": "別的"}) == (409, {"why": "changed"})
        status, got = post("/api/fact", remove)
        assert status == 200 and named(got, "路由器") is None
    finally:
        site.shutdown()
        site.server_close()
