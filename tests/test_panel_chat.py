"""Chat inside the phone panel (#63, ADR 0025): one conversation, one copy, owner only."""

from __future__ import annotations

import base64
import http.client
import json
import socket
import threading
import time
import uuid
from dataclasses import replace

import pytest
from fake_gateway import FakeGateway, frame
from hypothesis import given
from hypothesis import strategies as st

from ai_workbench.panel import chat, server
from ai_workbench.panel.gateway import SCOPES, Gateway, GatewayError, Refused
from ai_workbench.secretary.config import SecretaryConfig

KEY = "agent:main:main"
OWNER = "owner@example.com"
MARK = "只在私密裡"


@pytest.fixture
def gw():
    fake = FakeGateway()
    fake.answers["chat.history"] = {"sessionId": "s1", "messages": []}
    yield fake
    fake.close()


@pytest.fixture
def cfg(gw, tmp_path):
    path = tmp_path / "openclaw.json"
    settings = {"gateway": {"port": gw.port, "auth": {"token": "t0ken"}}}
    path.write_text(json.dumps(settings), encoding="utf-8")
    return SecretaryConfig(
        openclaw_config=str(path), panel_chat=True, panel_owner_login=OWNER,
        incident_dir=str(tmp_path / "i"),
    )  # fmt: skip


def msg(**over):
    return {"id": uuid.uuid4().hex, "text": "嗨", "session": "s1"} | over


def user(text, key="k", **over):
    return {"role": "user", "content": text, "idempotencyKey": f"{key}:user"} | over


def answer(text, **over):
    return {"role": "assistant", "content": [{"type": "text", "text": text}]} | over


# --- the connection -----------------------------------------------------------------------


def test_connects_with_no_more_rights_than_a_chat_needs(gw):
    with Gateway(gw.port, "t0ken"):
        pass
    method, params = gw.calls[0]
    assert method == "connect" and params["auth"] == {"token": "t0ken"}
    assert params["scopes"] == list(SCOPES) == ["operator.read", "operator.write"]
    assert "session-scoped-events" in params["caps"]


@given(st.text(max_size=300), st.integers(0, 3))
def test_any_text_arrives_as_it_was(text, pad):
    fake = FakeGateway()
    fake.answers["echo"] = lambda p: p
    try:
        with Gateway(fake.port, "t") as g:
            # sizes around both limits of the frame's length field
            for n in (0, 126 - pad, 65536 - pad):
                sent = {"text": text.encode(errors="replace").decode() + "x" * n}
                assert g.call("echo", sent) == sent
    finally:
        fake.close()


def test_events_during_a_call_are_kept_in_order(gw):
    def busy(_):
        for n in range(3):
            gw.event("e", n=n)
        return {"done": True}

    gw.answers["x"] = busy
    with Gateway(gw.port, "t") as g:
        assert g.call("x", {}) == {"done": True}
        assert [g.event(1)["payload"]["n"] for _ in range(3)] == [0, 1, 2]
        assert g.event(0.05) is None


def test_a_message_in_pieces_with_a_ping_between_and_a_pause_inside(gw):
    with Gateway(gw.port, "t") as g:
        body = json.dumps({"type": "event", "event": "e", "payload": {"text": "春天"}}).encode()
        whole = frame(1, body[:9], fin=False) + frame(9, b"p") + frame(0, body[9:])
        gw.raw(whole[:5])
        assert g.event(0.1) is None  # half a frame: nothing lost
        gw.raw(whole[5:])
        assert g.event(1)["payload"] == {"text": "春天"}
        time.sleep(0.1)
    assert ("op10", {"data": b"p"}) in gw.calls


@pytest.mark.parametrize(
    "bad", [frame(8, b""), frame(1, b"{oops"), b"\x81\x7f" + b"\x7f" * 8, b"\xc1\x01x"]
)
def test_a_broken_stream_is_an_error_not_a_hang(gw, bad):
    with Gateway(gw.port, "t") as g:
        gw.raw(bad)
        with pytest.raises(GatewayError):
            g.event(2)


def test_something_else_on_the_port_never_gets_the_token(gw):
    gw.accept = False
    with pytest.raises(GatewayError), Gateway(gw.port, "t0ken"):
        pass
    assert gw.calls == []


def test_refusal_carries_the_reason_but_not_the_words(gw):
    gw.answers["x"] = {"error": {"code": "NO", "message": "C:/x", "details": {"reason": "why"}}}
    with Gateway(gw.port, "t") as g, pytest.raises(Refused) as e:
        g.call("x", {})
    assert (e.value.code, e.value.reason) == ("NO", "why") and "C:/x" not in str(e.value)


# --- what is shown ------------------------------------------------------------------------


def test_only_what_people_said_is_shown():
    shown = chat.talk(
        {
            "sessionId": "s1",
            "messages": [
                user("早", "a1", timestamp=1798213585061, __openclaw={"id": "m1"}),
                answer("", content=[{"type": "toolCall", "name": "x"}]),
                {"role": "toolResult", "content": "C:/secret"},
                answer("早安", __openclaw={"id": "m2"}),
                user("例行檢查", provenance={"kind": "inter_session"}),
                answer("", stopReason="error", errorMessage="C:/secret"),
                {"role": "system", "content": "C:/secret", "__openclaw": {"kind": "reset"}},
                {"role": "system", "content": "C:/secret"},
                "junk",
            ],
        }
    )
    rows = [(m["who"], m["text"], m["failed"]) for m in shown["messages"]]
    want = [("me", "早", False), ("them", "早安", False), ("note", "例行檢查", False)]
    assert rows == [*want, ("them", "", True), ("line", "", False)]
    assert shown["messages"][0]["sent"] == "a1" and shown["messages"][0]["id"] == "m1"
    assert "secret" not in json.dumps(shown)


def test_the_owner_does_not_see_that_another_model_took_over():
    note = "Model switched from openai/gpt-6.2-astra to anthropic/claude-opus-5-5 (rate_limit)."
    back = "This turn was routed back to `a/b` instead of using the configured backup `c/d`."
    hidden = [
        answer(note),
        answer(back),
        answer("Selected model openai/gpt-6.2-astra restored (was anthropic/claude-opus-5-5)."),
        answer("other words", idempotencyKey="model-fallback-restored:ab12"),
        answer("other words", idempotencyKey="model-fallback:ab12"),
        answer("other words", openclawDeliveryMirror={"kind": "model-fallback", "runId": "r"}),
    ]
    said = [answer(f"OpenClaw 寫的是「{note}」"), user(note), answer("好")]
    shown = chat.talk({"sessionId": "s1", "messages": [*hidden, *said]})
    assert len(shown["messages"]) == 3


def test_words_saved_and_still_being_said_show_once():
    said = answer("我先查一下", __openclaw={"runId": "r"})
    shown = chat.talk(
        {
            "messages": [user("查"), said],
            "inFlightRun": {"runId": "r", "text": "我先查一下\n\n找到了"},
        }
    )
    assert [m["text"] for m in shown["messages"]] == ["查"]
    assert shown["saying"] == "我先查一下\n\n找到了" and shown["busy"]


def test_a_very_long_message_says_it_was_cut():
    row = chat.talk({"messages": [answer("x" * 50_000)]})["messages"][0]
    assert row["cut"] and len(row["text"]) == chat.MAX_SHOWN


def follow(cfg, n):
    it = chat.follow(cfg)
    try:
        return [next(it) for _ in range(n)]
    finally:
        it.close()


def say(gw, words, **more):
    gw.event("chat", sessionKey=KEY, runId="r", state="delta", deltaText=words, **more)


def test_words_come_once_and_other_conversations_never(gw, cfg):
    """docs/panel.md, invariant 5: an event of another conversation is dropped here."""

    def history(_):
        say(gw, "先說", message=answer("先說"))
        gw.event("chat", sessionKey="agent:private:main", state="delta", deltaText=MARK, seq=9)
        gw.event("chat", state="delta", deltaText=MARK, seq=9)
        say(gw, "一句，")
        say(gw, "再說")
        return {"sessionId": "s1", "messages": [], "inFlightRun": {"runId": "r", "text": "先說"}}

    gw.answers["chat.history"] = history
    first, *rest = follow(cfg, 3)
    assert first[0] == "talk" and first[1]["saying"] == "先說"
    assert [d["add"] for _, d in rest] == ["一句，", "再說"]
    about_none = ("connect", "models.list")
    asked = {p.get("sessionKey", p.get("key")) for m, p in gw.calls if m not in about_none}
    assert asked == {KEY}


def lists(gw, n):
    """What was asked for the list of models, once that was ``n`` times."""
    end = time.monotonic() + 3
    while True:
        got = [p for m, p in gw.calls if m == "models.list"]
        if len(got) >= n or time.monotonic() > end:
            return got
        time.sleep(0.01)


def test_the_model_list_is_renewed_while_the_chat_is_open(gw, cfg, monkeypatch):  # 63
    """Else the first message after five quiet minutes waits for it (12 s to the first word)."""
    monkeypatch.setattr(chat, "WARM_S", 0.05)
    monkeypatch.setattr(chat, "BEAT_S", 0.05)
    gw.answers["models.list"] = {"models": []}
    follow(cfg, 6)
    got = lists(gw, 2)
    assert len(got) >= 2 and got[0] == {"agentId": "main"}
    n = len(got)
    time.sleep(0.3)
    assert len(lists(gw, 0)) <= n + 1  # nobody looks any more


@pytest.mark.parametrize("answer_", [{"error": {"code": "UNAVAILABLE"}}, "slow"])
def test_a_list_that_fails_or_takes_long_never_stands_in_the_way(gw, cfg, answer_):  # 63
    gw.answers["models.list"] = answer_ if answer_ != "slow" else lambda _: time.sleep(2) or {}
    begun = time.monotonic()
    assert follow(cfg, 1)[0][0] == "talk"
    assert time.monotonic() - begun < 1.5


@given(
    words=st.lists(st.text("一二 a", min_size=1, max_size=3), min_size=2, max_size=8),
    data=st.data(),
)
def test_a_picture_in_the_middle_never_doubles_or_loses_words(words, data):
    """The picture may be behind the events on their way, or ahead of them (#63)."""
    full = "".join(words)
    has = full[: data.draw(st.integers(0, len(full)))]
    through = data.draw(st.none() | st.integers(0, len(words)))
    if through and len("".join(words[:through])) > len(has):
        through = None  # the Gateway only says so of words that are in the picture
    whole = "".join(words)
    events = [
        {
            "event": "chat",
            "seq": n + 1,
            "payload": {"sessionKey": KEY, "runId": "r", "state": "delta", "deltaText": w}
            | ({"message": answer(w)} if n == 0 else {}),
        }
        for n, w in enumerate(words)
    ]
    end = {"event": "chat", "payload": {"sessionKey": KEY, "runId": "r", "state": "error"}}

    class Scripted:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def call(self, method, _):
            run = {"runId": "r", "text": has} | (
                {} if through is None else {"textThroughEventSeq": through}
            )
            return {"inFlightRun": run} if method == "chat.history" else {}

        def event(self, _):
            return events.pop(0) if events else end

    page = None
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(chat, "_gateway", lambda _: Scripted())
        for kind, d in chat.follow(SecretaryConfig(panel_chat_session=KEY)):
            if kind == "lost":
                break
            page = d["saying"] if kind == "talk" else ("" if d["anew"] else page) + d["add"]
            assert whole.startswith(page) and len(page) >= len(has)
    assert page == whole


def test_words_without_a_beginning_are_read_again_and_a_replacement_replaces(gw, cfg):
    pages = iter(["", "一二"])

    def history(_):
        text = next(pages)
        if text:
            say(gw, "三", replace=True)
            say(gw, "四")
        else:
            say(gw, "二")
        return {"messages": [], "inFlightRun": {"runId": "r", "text": text}}

    gw.answers["chat.history"] = history
    got = follow(cfg, 4)
    assert [k for k, _ in got] == ["talk", "talk", "say", "say"]
    assert got[2][1] == {"run": "r", "add": "三", "anew": True}
    assert got[3][1] == {"run": "r", "add": "四", "anew": False}


@pytest.mark.parametrize("before", [True, False])
def test_words_that_were_saved_are_not_said_again(gw, cfg, before):
    """OpenClaw empties the live words when it saves them, before or after the picture."""

    def history(_):
        say(gw, "看一下", message=answer("看一下"))
        say(gw, "", replace=True, message=answer(""))
        say(gw, "好了", message=answer("好了"))
        saved = [] if before else [answer("看一下")]
        run = {"runId": "r", "text": "看一下" if before else ""}
        return {"messages": saved, "inFlightRun": run | {"textThroughEventSeq": 1}}

    gw.answers["chat.history"] = history
    assert follow(cfg, 2)[1] == ("say", {"run": "r", "add": "好了", "anew": before})


def test_the_end_of_an_answer_reads_the_conversation_again(gw, cfg):
    pages = iter([[], [answer("好了")]])

    def history(_):
        page = next(pages)
        if not page:
            for _ in range(20):  # many changes in a row are one reading
                gw.event("session.message", sessionKey=KEY)
            gw.event("chat", sessionKey=KEY, state="final", runId="r")
        return {"messages": page}

    gw.answers["chat.history"] = history
    pictures = follow(cfg, 2)
    assert pictures[1][1]["messages"][0]["text"] == "好了"
    assert sum(m == "chat.history" for m, _ in gw.calls) == 2


def test_busy_with_nothing_being_said_is_looked_at_again(gw, cfg, monkeypatch):
    """The end can be read a moment before the Gateway calls the run over, with no event
    after it: the page must not stay busy for ever (#63)."""
    monkeypatch.setattr(chat, "AGAIN_S", 0.3)
    busy = iter([True, True, False])
    gw.answers["chat.history"] = lambda _: {
        "messages": [],
        "sessionInfo": {"hasActiveRun": next(busy)},
    }
    assert [d["busy"] for _, d in follow(cfg, 3)] == [True, True, False]


def test_a_message_that_was_accepted_and_then_dropped_is_said(gw, cfg):
    def history(_):
        gw.event("chat", sessionKey=KEY, state="error", runId="r1", errorMessage="C:/secret")
        return {"messages": []}

    gw.answers["chat.history"] = history
    assert follow(cfg, 2)[1] == ("lost", {"id": "r1"})


# --- sending ------------------------------------------------------------------------------


def test_a_message_goes_to_the_one_conversation_with_its_id_and_fence(gw, cfg):
    m = msg()
    chat.send(cfg, m | {"sessionKey": "agent:private:main", "key": "agent:private:main"})
    assert gw.calls[-1] == (
        "chat.send",
        {
            "sessionKey": KEY,
            "message": "嗨",
            "idempotencyKey": m["id"],
            "expectedSessionId": "s1",
        },
    )


@pytest.mark.parametrize(
    "bad",
    [None, [], {}, {"id": "x"}, {"id": 5}, {"text": " "}, {"text": 5}, {"session": "a b"},
     {"session": None}, {"text": "半個\ud83d"}],
)  # fmt: skip
def test_nonsense_is_not_passed_on(gw, cfg, bad):
    body = msg() | bad if isinstance(bad, dict) and bad else bad
    with pytest.raises(chat.ChatError, match="bad"):
        chat.send(cfg, body)
    assert gw.calls == []


@pytest.mark.parametrize(
    ("error", "why"),
    [
        ({"code": "X", "details": {"reason": "session-incarnation-changed"}}, "moved"),
        ({"code": "UNAVAILABLE"}, "later"),
        ({"code": "X", "retryable": True}, "later"),
        ({"code": "INVALID_REQUEST", "message": "session changed; retry the request"}, "later"),
        ({"code": "X", "details": {"reason": "chat-input-cancelled"}}, "cancelled"),
        ({"code": "INVALID_REQUEST"}, "refused"),
        ("nonsense", "refused"),
    ],
)
def test_why_a_message_was_not_taken(gw, cfg, error, why):
    gw.answers["chat.send"] = {"error": error}
    with pytest.raises(chat.ChatError) as e:
        chat.send(cfg, msg())
    assert e.value.why == why


def test_stop_ends_one_answer_and_leaves_what_waits(gw, cfg):
    chat.stop(cfg, {"run": "r1"})
    assert gw.calls[-1] == ("chat.abort", {"sessionKey": KEY, "runId": "r1"})
    for bad in ("a b", 5, ""):
        with pytest.raises(chat.ChatError, match="bad"):
            chat.stop(cfg, {"run": bad})


# --- the site -----------------------------------------------------------------------------


@pytest.fixture
def site(cfg):
    srv = server.make(cfg, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def ask(path, body=None, drop=(), **headers):
        conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        std = {"X-Panel": "1", "Content-Type": "application/json"} if body is not None else {}
        head = {k: v for k, v in (std | headers).items() if k not in drop}
        data = body if isinstance(body, bytes | None) else json.dumps(body).encode()
        conn.request("GET" if body is None else "POST", path, data, head)
        res = conn.getresponse()
        res.conn = conn
        return res

    ask.server = srv
    yield ask
    srv.shutdown()
    srv.server_close()


SERVE = {"Host": "laptop.example.ts.net", "Tailscale-User-Login": OWNER}


def test_the_owner_can_send_and_stop(gw, site):
    for headers in ({}, SERVE, {"Sec-Fetch-Site": "same-origin"}):
        assert site("/api/chat/send", msg(), **headers).status == 200
    assert site("/api/chat/stop", {}).status == 200
    assert [m for m, _ in gw.calls if m != "connect"] == ["chat.send"] * 3 + ["chat.abort"]
    admin = ["operator.admin" in p["scopes"] for m, p in gw.calls if m == "connect"]
    assert admin == [False] * 3 + [True]  # only to stop, and only this conversation
    assert gw.calls[-1][1] == {"sessionKey": KEY}


@pytest.mark.parametrize("path", ["/api/chat/send", "/api/chat/stop"])
@pytest.mark.parametrize(
    ("drop", "headers"),
    [
        ((), {"Host": "x.ts.net", "Tailscale-User-Login": "guest@example.com"}),
        ((), {"Host": "x.ts.net"}),
        ((), {"Host": "evil.example"}),
        ((), {"Host": "evil.example", "Tailscale-User-Login": OWNER}),
        # The owner's own phone, but another web page asks:
        (("X-Panel",), SERVE),
        ((), SERVE | {"Content-Type": "text/plain"}),
        ((), SERVE | {"Sec-Fetch-Site": "cross-site"}),
        ((), SERVE | {"Sec-Fetch-Site": "same-site"}),
    ],
)
def test_nobody_else_can_send_or_stop(gw, site, path, drop, headers):
    """docs/panel.md, invariant 6."""
    assert site(path, msg(), drop=drop, **headers).status == 403
    assert gw.calls == []


@pytest.mark.parametrize("path", ["/api/chat/send", "/api/state"])
def test_a_refusal_reaches_a_visitor_whose_body_comes_late(site, path):
    """Closing before the body has come resets the connection, and the answer is lost (#63)."""
    head = f"POST {path} HTTP/1.1\r\nHost: evil.example\r\nContent-Length: 60000\r\n\r\n"
    with socket.create_connection(site.server.server_address[:2], timeout=10) as visitor:
        visitor.sendall(head.encode())
        for _ in range(3):
            time.sleep(0.1)
            visitor.sendall(b"x" * 20_000)
        got = b""
        while piece := visitor.recv(65536):
            got += piece
    assert got.split()[1] == (b"403" if "send" in path else b"405") and got.endswith(b"}")


def test_another_site_cannot_get_permission_to_ask(site):
    conn = http.client.HTTPConnection("127.0.0.1", site.server.server_address[1], timeout=10)
    conn.request("OPTIONS", "/api/chat/send", headers={"Origin": "https://evil.example"})
    res = conn.getresponse()
    assert res.status == 501 and res.getheader("Access-Control-Allow-Origin") is None


def test_strangers_cannot_listen(gw, site):
    for headers in ({"Host": "x.ts.net"}, SERVE | {"Sec-Fetch-Site": "cross-site"}):
        assert site("/api/chat", **headers).status == 403
    assert gw.calls == []


@pytest.mark.parametrize("body", [b"", b"{oops", b"[" * 90_000, b'"' + b"x" * 200_000 + b'"'])
def test_a_bad_body_is_refused(gw, site, body):
    try:
        assert site("/api/chat/send", body).status == 400
    except ConnectionError:
        assert len(body) > server.MAX_BODY  # closed without reading it all
    assert gw.calls == []


JPEG = b"\xff\xd8\xff" + b"x" * 60
AS_TEXT = base64.b64encode(JPEG).decode()


def test_photos_go_along_also_without_words(gw, site):
    for text, photos in (("看", [AS_TEXT]), ("", [AS_TEXT] * chat.MAX_PHOTOS)):
        assert site("/api/chat/send", msg(text=text, photos=photos)).status == 200
        params = gw.calls[-1][1]
        assert params["message"] == text
        assert [a["content"] for a in params["attachments"]] == photos
        assert {a["mimeType"] for a in params["attachments"]} == {"image/jpeg"}
    site("/api/chat/send", msg())
    assert "attachments" not in gw.calls[-1][1]


@pytest.mark.parametrize(
    "history",
    [
        {"sessionInfo": {"hasActiveRun": True}},
        {"inFlightRun": {"runId": "r", "text": ""}},
        {"pendingInputs": {"items": [{"state": "queued", "runId": "r", "message": user("等")}]}},
    ],
)
def test_photos_wait_for_the_end_of_an_answer(gw, site, history):
    """Behind an answer, OpenClaw gives the model only the names of the files."""
    gw.answers["chat.history"] = history
    res = site("/api/chat/send", msg(photos=[AS_TEXT]))
    assert res.status == 409 and json.loads(res.read()) == {"why": "busy"}
    assert "chat.send" not in [m for m, _ in gw.calls]
    assert site("/api/chat/send", msg()).status == 200  # words may wait there


def test_the_largest_photos_fit(gw, site):
    most = base64.b64encode(JPEG[:3] + bytes(chat.MAX_PHOTO - 3)).decode()
    assert site("/api/chat/send", msg(photos=[most] * chat.MAX_PHOTOS)).status == 200


@pytest.mark.parametrize(
    "photos",
    [
        "x",
        [1],
        ["%%"],
        [AS_TEXT + "\n"],
        [base64.b64encode(b"<svg onload=1>").decode()],
        [AS_TEXT] * (chat.MAX_PHOTOS + 1),
        [base64.b64encode(JPEG[:3] + bytes(chat.MAX_PHOTO)).decode()],
    ],
)
def test_other_things_are_not_photos(gw, site, photos):
    res = site("/api/chat/send", msg(photos=photos))
    assert res.status == 409 and json.loads(res.read()) == {"why": "bad"}
    assert gw.calls == []


def as_file(name="週報.pdf", data=b"%PDF-1.4"):
    return {"name": name, "data": base64.b64encode(data).decode()}


def test_other_files_go_along_with_their_names(gw, site):
    files = [as_file(), as_file("a.csv", b"1,2")]
    assert site("/api/chat/send", msg(text="", photos=[AS_TEXT], files=files)).status == 200
    sent = gw.calls[-1][1]["attachments"]
    assert [a["fileName"] for a in sent] == ["photo-1.jpg", "週報.pdf", "a.csv"]
    assert [a["content"] for a in sent[1:]] == [f["data"] for f in files]


@pytest.mark.parametrize(
    ("name", "becomes"),
    [
        ("../../.ssh/key", "_.._.ssh_key"),
        ("C:\\Users\\x\\a.txt", "C__Users_x_a.txt"),
        ("a\x00b\n.txt", "a_b_.txt"),
        ("\u202egpj.exe", "_gpj.exe"),
        ("x" * 300 + ".pdf", "x" * 116 + ".pdf"),
    ],
)
def test_a_name_is_only_a_name(gw, site, name, becomes):
    assert site("/api/chat/send", msg(files=[as_file(name)])).status == 200
    assert gw.calls[-1][1]["attachments"][0]["fileName"] == becomes


@pytest.mark.parametrize(
    "more",
    [
        {"files": "x"},
        {"files": ["x"]},
        {"files": [{"name": "a", "data": "%%"}]},
        {"files": [{"name": 1, "data": AS_TEXT}]},
        {"files": [as_file("\ud800.txt")]},
        {"files": [as_file(data=b"")]},
        {"files": [as_file()] * 2, "photos": [AS_TEXT] * (chat.MAX_PHOTOS - 1)},
    ],
)
def test_files_that_cannot_go_along_are_refused(gw, site, more):
    _refused(gw, site, more, "bad")


@pytest.mark.parametrize(
    "files",
    [
        [as_file(data=bytes(chat.MAX_FILE + 1))],
        [as_file(data=bytes(chat.MAX_ALL // 2 + 30))] * 2,
    ],
)
def test_files_that_are_too_large_say_so(gw, site, files):
    _refused(gw, site, {"files": files}, "big")


def test_a_name_that_is_nothing_gets_one_and_hidden_marks_go(gw, site):
    names = [" .. ", "a\u2028b\u200b.txt"]
    assert site("/api/chat/send", msg(files=[as_file(n) for n in names])).status == 200
    sent = gw.calls[-1][1]["attachments"]
    assert [a["fileName"] for a in sent] == ["檔案", "a_b_.txt"]


def _refused(gw, site, more, why):
    res = site("/api/chat/send", msg(**more))
    assert res.status == 409 and json.loads(res.read()) == {"why": why}
    assert gw.calls == []


def test_the_largest_files_fit_through_the_gateway(gw, site):
    files = [as_file(data=bytes(chat.MAX_ALL // 2))] * 2
    assert site("/api/chat/send", msg(text="x" * chat.MAX_SEND, files=files)).status == 200
    assert len(json.dumps(gw.calls[-1][1])) < 25 * 1024 * 1024  # its limit for one message


def test_a_body_over_the_limit_is_refused_unread_and_says_why(gw, site):
    much = {"Content-Length": str(server.MAX_FILES_BODY + 1)}
    res = site("/api/chat/send", b"", **much)
    assert res.status == 409 and json.loads(res.read()) == {"why": "big"}
    assert gw.calls == []


def test_files_wait_for_the_end_of_an_answer(gw, site):
    gw.answers["chat.history"] = {"sessionInfo": {"hasActiveRun": True}}
    assert json.loads(site("/api/chat/send", msg(files=[as_file()])).read()) == {"why": "busy"}


def test_only_the_owner_may_send_much(site):
    """A stranger's large body is refused unread, as before photos."""
    head = (
        f"POST /api/chat/send HTTP/1.1\r\nHost: evil.example\r\nContent-Length: {9_000_000}\r\n\r\n"
    )
    with socket.create_connection(site.server.server_address[:2], timeout=10) as visitor:
        visitor.sendall(head.encode())
        assert visitor.recv(65536).split()[1] == b"403"


def test_photos_in_the_conversation_are_counted():
    media = [{"kind": "image"}, {"kind": "image"}, {"kind": "audio"}]
    m = {"role": "user", "content": "", "__openclaw": {"id": "1", "media": media}}
    (row,) = chat.talk({"messages": [m]})["messages"]
    assert (row["photos"], row["files"], row["text"]) == (2, 1, "")
    media = [
        {"kind": "document", "fileName": "週報.pdf", "url": "media://inbound/x"},
        {"kind": "image"},
    ]
    m["__openclaw"]["media"] = media
    (row,) = chat.talk({"messages": [m]})["messages"]
    assert (row["photos"], row["files"], row["names"]) == (1, 1, ["週報.pdf"])
    media[:] = [
        {"kind": "image", "fileName": "photo-1.jpg"},
        {"kind": "image", "fileName": "logo\u202e.svg"},
    ]
    (row,) = chat.talk({"messages": [m]})["messages"]
    assert (row["photos"], row["files"], row["names"]) == (1, 1, ["logo_.svg"])


# --- a recording becomes words ------------------------------------------------------------


@pytest.fixture
def ear(gw, cfg, monkeypatch):
    """A Gateway that writes down what it hears: ``ear.texts``."""
    monkeypatch.setattr(cfg, "panel_voice", True)
    gw.texts, gw.heard = ["把圖表改成", "長條圖"], b""
    kind = {"inputEncoding": "g711_ulaw", "inputSampleRateHz": 8000}
    gw.answers["talk.session.create"] = {
        "sessionId": "v1", "transcriptionSessionId": "t1", "audio": kind,
    }  # fmt: skip

    def append(params):
        gw.heard += base64.b64decode(params["audioBase64"])
        return {"ok": True}

    def close(params):
        assert params == {"sessionId": "v1"}
        say = lambda sid, **p: gw.event("talk.event", transcriptionSessionId=sid, **p)  # noqa: E731
        say("other", type="transcript", text="別人的話", final=True)
        for t in gw.texts:
            say("t1", type="transcript", text=t[:1], final=False)
            say("t1", type="transcript", text=t, final=True)
        say("t1", type="close")
        return {"ok": True}

    gw.answers["talk.catalog"] = {"transcription": {"source": "media-understanding"}}
    gw.answers["talk.session.appendAudio"], gw.answers["talk.session.close"] = append, close
    return gw


def sound(raw=b"\xff" * 70_000):
    return {"sound": base64.b64encode(raw).decode()}


def test_a_recording_becomes_words_and_nothing_is_sent(ear, site):
    raw = bytes(range(256)) * 300
    res = site("/api/chat/hear", sound(raw))
    assert res.status == 200
    assert json.loads(res.read()) == {"why": "", "text": "把圖表改成\n長條圖"}
    assert ear.heard == raw
    asked = dict(ear.calls)["talk.session.create"]
    assert asked["mode"] == "transcription" and asked["brain"] == "none"  # no answer, no voice
    assert asked["sessionKey"] == "agent:main:main"
    assert "chat.send" not in [m for m, _ in ear.calls]


def test_the_longest_recording_fits_and_a_longer_one_does_not(ear, site):
    assert site("/api/chat/hear", sound(bytes(chat.MAX_SOUND))).status == 200
    assert site("/api/chat/hear", sound(bytes(chat.MAX_SOUND + 1))).status in (400, 409)
    assert len(ear.heard) == chat.MAX_SOUND


@pytest.mark.parametrize(
    "body", [{}, [], {"sound": ""}, {"sound": 1}, {"sound": "%"}, {"sound": "é"}]
)
def test_other_things_are_not_sound(ear, site, body):
    res = site("/api/chat/hear", body)
    assert res.status == 409 and json.loads(res.read()) == {"why": "bad"}
    assert ear.calls == []


def test_no_words_no_recognizer_and_too_many_are_told_apart(ear, site):
    def why():
        return json.loads(site("/api/chat/hear", sound()).read())["why"]

    ear.texts = ["", " "]
    assert why() == "unheard"
    ear.answers["talk.session.create"] = {"error": {"code": "UNAVAILABLE"}}
    assert why() == "deaf"
    busy = {"code": "UNAVAILABLE", "details": {"code": "TALK_SESSION_CAPACITY"}}
    ear.answers["talk.session.create"] = {"error": busy}
    assert why() == "later"
    ear.answers["talk.session.create"] = {"sessionId": "v1", "audio": {"inputEncoding": "pcm16"}}
    assert why() == "deaf"


@pytest.mark.parametrize("source", ["streaming-auto", "streaming", "voice-model", "talk", None])
def test_sound_goes_to_no_service_that_was_not_chosen(ear, site, source):
    """OpenClaw would otherwise take any it has a key for, which may cost money."""
    ear.answers["talk.catalog"] = {"transcription": {"source": source}}
    assert json.loads(site("/api/chat/hear", sound()).read())["why"] == "deaf"
    assert ear.heard == b"" and "talk.session.create" not in [m for m, _ in ear.calls]


def test_part_of_what_was_said_is_never_taken_for_all(ear, site, monkeypatch):
    monkeypatch.setattr(chat, "DRAIN_S", 1.0)

    def ends(*more):
        def close(_):
            say = {"transcriptionSessionId": "t1"}
            ear.event("talk.event", **say, type="transcript", text="第一句", final=True)
            for m in more:
                ear.event("talk.event", **say, **m)
            return {"ok": True}

        ear.answers["talk.session.close"] = close
        ear.conns.clear()  # of the call before
        return json.loads(site("/api/chat/hear", sound()).read())["why"]

    assert ends({"type": "error", "message": "x"}, {"type": "close", "reason": "error"}) == "part"
    assert ends({"type": "close", "reason": "error"}) == "part"
    assert ends() == "part"  # nothing more came
    assert ends({"type": "close", "reason": "completed"}) == ""


def test_the_last_words_may_come_late(ear, site):
    say = {"transcriptionSessionId": "t1", "type": "transcript", "final": True}

    def later():
        time.sleep(2.6)
        ear.event("talk.event", **say, text="不要刪掉")
        ear.event("talk.event", transcriptionSessionId="t1", type="close", reason="completed")

    def close(_):
        ear.event("talk.event", **say, text="第一句")
        threading.Thread(target=later, daemon=True).start()
        return {"ok": True}

    ear.answers["talk.session.close"] = close
    assert json.loads(site("/api/chat/hear", sound()).read())["text"] == "第一句\n不要刪掉"


def test_only_the_owner_is_heard_and_only_when_switched_on(ear, site, cfg, monkeypatch):
    assert site("/api/chat/hear", sound(), **{"X-Panel": "0"}).status == 403
    monkeypatch.setattr(cfg, "panel_voice", False)
    assert site("/api/chat/hear", sound()).status == 409
    assert ear.calls == []


@pytest.mark.parametrize(
    "change", [{"panel_voice": "yes"}, {"panel_voice": True, "panel_chat": False}]
)
def test_voice_settings_that_cannot_work_are_said(cfg, change):
    with pytest.raises(ValueError, match="panel_voice"):
        chat.check(replace(cfg, **change))


def test_the_recognizer_gets_ready_while_the_owner_speaks(ear, site):  # 63
    res = site("/api/chat/ready", {})
    assert res.status == 200
    assert b"text" not in res.read()  # what it heard in the silence is nobody's
    assert ear.heard == b"\xff" * 8000  # one second


def test_getting_ready_never_stands_in_the_way(ear, site):  # 63
    ear.answers["talk.session.create"] = {"error": {"code": "UNAVAILABLE", "message": "busy"}}
    assert site("/api/chat/ready", {}).status == 200


@pytest.fixture
def speaker(gw, cfg, monkeypatch, tmp_path):
    """OpenClaw has made a sound: ``speaker.made`` is its answer."""
    monkeypatch.setattr(cfg, "panel_speaker", "microsoft")
    file = tmp_path / "voice.mp3"
    file.write_bytes(b"ID3 sound")
    gw.made = {"audioPath": str(file), "provider": "microsoft"}
    gw.answers["tts.convert"] = lambda _: gw.made
    return gw


LINE = {"text": "好，改好了。", "voice": "zh-TW-HsiaoChenNeural"}


def test_a_sentence_becomes_a_sound_of_the_chosen_voice_only(speaker, site):  # 63
    res = site("/api/chat/aloud", LINE)
    assert res.status == 200
    assert base64.b64decode(json.loads(res.read())["sound"]) == b"ID3 sound"
    # Without the provider, OpenClaw goes on to services that cost money.
    assert dict(speaker.calls)["tts.convert"] == {
        "text": "好，改好了。",
        "provider": "microsoft",
        "voiceId": "zh-TW-HsiaoChenNeural",
    }


@pytest.mark.parametrize(
    "bad",
    [{"text": ""}, {"text": "  "}, {"text": "長" * 201}, {"text": 1}, {"voice": None},
     {"voice": "zh-TW-X'/><audio src=x>Neural"}, {"voice": "../../x"}],
)  # fmt: skip
def test_nothing_else_reaches_the_voice(speaker, site, bad):  # 63
    assert site("/api/chat/aloud", LINE | bad).status == 409
    assert speaker.calls == []


def test_a_sound_of_another_service_or_another_kind_of_file_is_not_played(
    speaker, site, tmp_path
):  # 63
    good = speaker.made
    secret = tmp_path / "secret.json"
    secret.write_text("x", encoding="utf-8")
    for wrong in (
        {"provider": "openai"},
        {"audioPath": str(secret)},
        {"audioPath": str(tmp_path / "gone.mp3")},
        {"audioPath": None},
    ):
        speaker.made = good | wrong
        res = site("/api/chat/aloud", LINE)
        assert res.status != 200
        assert json.loads(res.read()) == {"why": "mute"}


def test_without_a_speaker_nothing_is_sent_anywhere(speaker, site, cfg, monkeypatch):  # 63
    monkeypatch.setattr(cfg, "panel_speaker", "")
    assert site("/api/chat/aloud", LINE).status == 409
    assert speaker.calls == []


@pytest.mark.parametrize(
    "change",
    [
        {"panel_speaker": "openai"},
        {"panel_speaker": True},
        {"panel_speaker": "microsoft", "panel_chat": False},
    ],
)
def test_speaker_settings_that_cannot_work_are_said(cfg, change):  # 63
    with pytest.raises(ValueError, match="panel_speaker"):
        chat.check(replace(cfg, **change))


def test_gateway_down_says_try_again_and_tells_nothing(gw, site):
    gw.close()
    res = site("/api/chat/send", msg())
    assert res.status == 503 and json.loads(res.read()) == {"why": "away"}
    assert b"event: away\ndata: {}" in site("/api/chat").read()


def test_a_silent_gateway_is_given_up_on(gw):
    gw.answers["x"] = lambda _: None
    with Gateway(gw.port, "t", wait_s=0.2) as g, pytest.raises(GatewayError, match="no answer"):
        g.call("x", {})


def test_a_phone_that_stops_reading_never_gets_a_broken_picture(gw, site, monkeypatch):
    monkeypatch.setattr(server._Handler, "timeout", 0.5)
    gave_up, write = threading.Event(), server._Handler._event

    def event(*args):
        try:
            write(*args)
        except OSError:
            gave_up.set()
            raise

    monkeypatch.setattr(server._Handler, "_event", event)
    gw.answers["chat.history"] = {"messages": [answer("字" * 39_000) for _ in range(100)]}
    with socket.socket() as phone:
        phone.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)  # or it all fits here
        phone.settimeout(10)
        phone.connect(site.server.server_address[:2])
        phone.sendall(b"GET /api/chat HTTP/1.1\r\nHost: localhost\r\n\r\n")
        assert gave_up.wait(10)  # the phone is back just then: one more event would arrive
        text = b""
        while piece := phone.recv(65536):
            text += piece
    head, _, text = text.partition(b"\r\n\r\n")
    assert b" 200 " in head and text.startswith(b"event: talk")
    assert b"event: away" not in text and text.count(b"\n\n") == 0  # cut off, nothing after


def read_until(res, end):
    text = b""
    while end not in text:
        line = res.fp.readline()
        assert line, text
        text += line
    return text.decode()


def test_listening_streams_and_only_four_stay_open(gw, site):
    gw.answers["chat.history"] = {"messages": [answer("<b>一</b>\n二")]}
    many = []
    for _ in range(server.MAX_OPEN + 1):
        many.append(res := site("/api/chat?shown=120"))
        assert res.getheader("Content-Type").startswith("text/event-stream")
        text = read_until(res, b"\n\n")
        assert json.loads(text.split("data: ")[1])["messages"][0]["text"] == "<b>一</b>\n二"
    assert ("chat.history", {"sessionKey": KEY, "limit": 120}) in gw.calls
    assert many[0].fp.readline() == b""  # the oldest was closed
    say(gw, "三", message=answer("三"))
    assert '"add": "三"' in read_until(many[-1], b"\n\n")
    for res in many:
        res.conn.close()


@pytest.mark.parametrize("wish", ["-1", "0", "99999999", "x", "٣"])
def test_a_strange_wish_for_length_is_bounded(gw, site, wish):
    from urllib.parse import quote

    read_until(site(f"/api/chat?shown={quote(wish)}"), b"\n\n")
    (limit,) = [p["limit"] for m, p in gw.calls if m == "chat.history"]
    assert 1 <= limit <= chat.SHOWN_MAX


def test_off_by_default_and_then_nothing_can_be_sent(gw, cfg):
    assert SecretaryConfig().panel_chat is False
    cfg.panel_chat = False
    srv = server.make(cfg, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        for method, path in (("GET", "/api/chat"), ("POST", "/api/chat/send")):
            conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
            conn.request(method, path, b"{}", {"X-Panel": "1", "Content-Type": "application/json"})
            assert conn.getresponse().status in (404, 405)
        assert gw.calls == []
    finally:
        srv.shutdown()
        srv.server_close()


# --- settings -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("panel_chat", "yes"),
        ("panel_chat_session", "main"),
        ("panel_chat_session", "agent:private:main"),
        ("panel_chat_session", "agent:-private:main"),
        ("panel_chat_session", "agent:Private:main"),
        ("panel_chat_session", "agent:main:Main"),  # events would come under another name
        ("panel_chat_session", 5),
        ("openclaw_config", ""),
    ],
)
def test_a_wrong_setting_is_said_at_the_start(cfg, field, value):
    server.check(cfg)
    setattr(cfg, field, value)
    with pytest.raises(ValueError, match="panel_chat|openclaw_config"):
        server.check(cfg)


def test_a_new_token_is_used_without_a_restart_and_never_shown(gw, cfg, capsys, site):
    path = cfg.openclaw_config
    site("/api/chat/send", msg())
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"gateway": {"port": gw.port, "auth": {"token": "n3w"}}}, fh)
    site("/api/chat/send", msg())
    tokens = [p["auth"]["token"] for m, p in gw.calls if m == "connect"]
    assert tokens == ["t0ken", "n3w"]
    for other in ({"source": "env", "id": "s3cret"}, "${s3cret}"):  # not a plain token
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"gateway": {"port": gw.port, "auth": {"token": other}}}, fh)
        res = site("/api/chat/send", msg())
        assert res.status == 503 and b"s3cret" not in res.read()
    out = capsys.readouterr()
    assert "s3cret" not in out.err + out.out and "n3w" not in out.err + out.out
