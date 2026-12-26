"""Finding what was said before (#63, docs/panel.md)."""

import json
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fake_gateway import FakeGateway

from ai_workbench.panel import chat, find
from ai_workbench.secretary import cards
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import SecretaryConfig

ZONE = ZoneInfo("Asia/Taipei")
MAIN = "agent:main:main"
TODAY = date(2026, 12, 25)  # a Friday


@pytest.fixture
def gw():
    fake = FakeGateway()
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


def said(text, *, key=MAIN, mid="m1", at=None, role="user"):
    at = at or datetime.now(UTC)
    return {
        "sessionKey": key, "sessionId": "s1", "messageId": mid, "role": role,
        "timestamp": at.timestamp() * 1000, "snippet": text,
    }  # fmt: skip


def answers(gw, *talk):
    """Like OpenClaw: a sentence is found when it has every word asked for."""

    def search(p):
        mine = [m for m in talk if m["sessionKey"] in p["sessionKeys"]]
        hits = [m for m in mine if all(w in m["snippet"] for w in p["query"].split())]
        return {"results": hits[: p["limit"]]}

    gw.answers["sessions.search"] = search


@pytest.mark.parametrize(
    ("text", "rest", "word", "first", "last"),
    [
        ("昨天說的民宿", "說的民宿", "昨天", date(2026, 12, 24), date(2026, 12, 24)),
        ("上週 民宿", "民宿", "上週", date(2026, 12, 14), date(2026, 12, 20)),
        ("上個月民宿", "民宿", "上個月", date(2026, 11, 1), date(2026, 11, 30)),
        ("12月的民宿", "的民宿", "2026 年 12 月", date(2026, 12, 1), date(2026, 12, 31)),
        ("民宿 2 月", "民宿", "2026 年 2 月", date(2026, 2, 1), date(2026, 2, 28)),
    ],
)
def test_words_for_a_time_become_days(text, rest, word, first, last):
    got, name, span = find.when(text, TODAY)
    assert (got.strip(), name) == (rest, word)
    assert span == (first, last + timedelta(days=1))


def test_a_month_that_has_not_come_yet_is_last_years():
    assert find.when("11月", date(2026, 3, 1))[2] == (date(2025, 11, 1), date(2025, 12, 1))
    assert find.when("上個月", date(2026, 1, 5))[2] == (date(2025, 12, 1), date(2026, 1, 1))
    assert find.when("民宿", TODAY) == ("民宿", "", None)


def test_only_the_owners_own_conversations_are_searched_and_shown(gw, cfg):
    store, now = CommitmentStore(cfg.commitments_file), datetime.now(ZONE)
    home = store.open_space("搬家").id
    a, b = store.add("找房子", now, space=home).id, store.add("報稅", now).id
    ka, kb = cards.note(cfg, a, now), cards.note(cfg, b, now)
    talk = [
        said("貓 1", key=ka),
        said("貓 2", key=kb),
        said("貓 3"),
        said("貓 4", key="agent:private:main"),
    ]
    gw.answers["sessions.search"] = {"results": talk}  # as if it did not keep to what was asked
    got = find.find(cfg, {"text": "貓"})
    assert set(gw.calls[-1][1]["sessionKeys"]) == {MAIN, ka, kb}
    assert [(x["card"], x["space"], x["title"]) for x in got["found"]] == [
        (a, home, "找房子"), (b, "", "報稅"), ("", "", ""),
    ]  # fmt: skip
    find.find(cfg, {"text": "貓", "space": home})
    assert gw.calls[-1][1]["sessionKeys"] == [ka]
    find.find(cfg, {"text": "貓", "space": ""})
    assert set(gw.calls[-1][1]["sessionKeys"]) == {MAIN, kb}
    cfg.panel_cards = False
    find.find(cfg, {"text": "貓"})
    assert gw.calls[-1][1]["sessionKeys"] == [MAIN]


def test_a_sentence_finds_what_was_said_in_other_words(gw, cfg):
    answers(
        gw,
        said("河邊那間民宿可以帶貓嗎", mid="a"),
        said("民宿的價錢", mid="b"),
        said("[cron:1 晨報] 河邊民宿帶貓", mid="job"),
    )
    got = find.find(cfg, {"text": "上次說的帶貓的民宿是哪間？"})
    assert [x["id"] for x in got["found"]] == ["a"] and not got["near"]  # all the words
    got = find.find(cfg, {"text": "河邊民宿帶貓去"})
    assert [x["id"] for x in got["found"]] == ["a"] and got["near"]  # the closest
    assert find.find(cfg, {"text": "火星"})["found"] == []


def test_a_time_limits_what_is_found(gw, cfg):
    now = datetime.now(ZONE).replace(hour=12)
    answers(
        gw, said("民宿", mid="new", at=now), said("民宿", mid="old", at=now - timedelta(days=1))
    )
    got = find.find(cfg, {"text": "昨天的民宿"})
    assert ([x["id"] for x in got["found"]], got["when"]) == (["old"], "昨天")
    with pytest.raises(chat.ChatError, match="words"):
        find.find(cfg, {"text": "昨天"})


def test_what_is_on_the_list_is_found_too_also_when_done(gw, cfg):
    store, now = CommitmentStore(cfg.commitments_file), datetime.now(ZONE)
    cid = store.add("找房子", now).id
    store.write_page(cid, now, decided="要能養貓")
    store.done(cid, now)
    answers(gw)
    got = find.find(cfg, {"text": "養貓"})["things"]
    assert [(t["id"], t["title"], t["line"][6:]) for t in got] == [(cid, "找房子", "要能養貓")]


@pytest.mark.parametrize(
    "body",
    [None, {}, {"text": " "}, {"text": "x" * 201}, {"text": 5}, {"text": "\ud800"},
     {"text": "貓", "space": "../x"}, {"text": "貓", "space": 5}],
)  # fmt: skip
def test_odd_questions_never_reach_openclaw(gw, cfg, body):
    with pytest.raises(chat.ChatError, match="bad"):
        find.find(cfg, body)
    assert gw.calls == []


def test_a_place_in_the_talk_is_opened_and_paged(gw, cfg):
    row = {"role": "user", "content": "貓", "timestamp": 1, "__openclaw": {"id": "m1"}}
    older = "history-page:" + "a" * 20
    gw.answers["chat.history"] = {"messages": [row], "olderCursor": older, "newerCursor": "x y"}
    got = find.around(cfg, {"card": "", "id": "m1", "session": "s1"})
    assert [m["id"] for m in got["messages"]] == ["m1"]
    assert (got["older"], got["newer"]) == (older, "")
    asked = gw.calls[-1][1]
    assert (asked["sessionKey"], asked["messageId"], asked["sessionId"]) == (MAIN, "m1", "s1")
    find.around(cfg, {"card": "C1225-1", "page": older})
    asked = gw.calls[-1][1]
    assert (asked["sessionKey"], asked["cursor"]) == ("agent:main:card-c1225-1", older)
    n = len(gw.calls)
    for bad in (
        {"page": "x"},
        {"id": "m 1", "session": "s1"},
        {"id": "m1"},
        {"card": "main"},
        None,
    ):
        with pytest.raises(chat.ChatError, match="bad"):
            find.around(cfg, bad)
    assert len(gw.calls) == n
