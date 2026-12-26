"""Sentences the owner pinned (#63, docs/panel.md)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_workbench.panel import chat, pins, server, view
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 26, 12, tzinfo=UTC)
SAID = {
    "op": "pin", "id": "0f" * 16, "text": "山腳那間\n8 分鐘", "who": "them", "card": "C1226-3",
    "message": "m1", "session": "s1", "said": "2026-12-26T01:00:00+00:00",
}  # fmt: skip


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(commitments_file=str(tmp_path / "commitments.jsonl"), panel_chat=True)


def test_a_sentence_is_pinned_once_shown_and_taken_down(cfg):
    for _ in range(2):  # the phone may send it again
        assert pins.change(cfg, SAID, NOW) == {"id": SAID["id"]}
    again = SAID | {"id": "b1" * 16}  # the answer was lost and the owner tapped again
    assert pins.change(cfg, again, NOW) == {"id": SAID["id"]}
    pins.change(cfg, SAID | {"id": "a0" * 16, "text": "b", "card": "", "session": ""}, NOW)
    seen = view.snapshot(cfg, NOW)["pins"]
    assert seen["ok"] and [p["text"] for p in seen["items"]] == ["b", "山腳那間 8 分鐘"]
    old = seen["items"][1]
    assert (old["card"], old["message"], old["session"]) == ("C1226-3", "m1", "s1")
    for _ in range(2):
        pins.change(cfg, {"op": "unpin", "id": SAID["id"]}, NOW)
    assert [p["text"] for p in pins.shown(cfg)] == ["b"]


@pytest.mark.parametrize(
    "odd",
    [
        {"op": "x"}, {"id": "../x"}, {"id": 3}, {"text": " \n"}, {"text": None}, {"who": "note"},
        {"card": "../x"}, {"message": "a b"}, {"message": ""}, {"session": "a/b"}, {"said": "x"},
    ],
)  # fmt: skip
def test_what_makes_no_sense_is_not_kept(cfg, odd):
    with pytest.raises(chat.ChatError, match="bad"):
        pins.change(cfg, SAID | odd, NOW)
    assert not pins.file(cfg).exists()


def test_no_more_than_the_page_shows(cfg):
    assert pins.MOST == view.MAX_ITEMS
    for n in range(pins.MOST):
        pins.change(cfg, SAID | {"id": f"{n:032x}", "text": f"{n}"}, NOW)
    with pytest.raises(chat.ChatError, match="full"):
        pins.change(cfg, SAID, NOW)


def test_a_broken_or_missing_place_is_said_and_never_written_over(cfg, tmp_path):
    pins.file(cfg).write_text("{oops", "utf-8")
    srv = server.make(cfg, 0, clock=lambda: NOW)
    try:
        with pytest.raises(chat.ChatError, match="broken"):
            srv.pin(cfg, SAID)
    finally:
        srv.server_close()
    assert pins.file(cfg).read_text("utf-8") == "{oops"
    assert view.snapshot(cfg, NOW)["pins"]["ok"] is False
    cfg.commitments_file = str(tmp_path / "typo" / "commitments.jsonl")
    with pytest.raises(chat.ChatError, match="broken"):
        pins.change(cfg, SAID, NOW)
    assert not Path(tmp_path / "typo").exists()


def test_words_that_cannot_be_written_are_replaced(cfg):
    pins.change(cfg, SAID | {"text": "a\ud800b" + "長" * 900}, NOW)
    assert pins.shown(cfg)[0]["text"].startswith("a?b長") and len(pins.shown(cfg)[0]["text"]) == 500
