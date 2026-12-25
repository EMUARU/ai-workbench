"""Chat inside the phone panel (#63, ADR 0025): one conversation, one copy, owner only."""

from __future__ import annotations

import http.client
import json
import socket
import threading
import time
import uuid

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


def test_words_come_once_and_other_conversations_never(gw, cfg):
    """docs/panel.md, invariant 5: an event of another conversation is dropped here."""

    def history(_):
        # The first two are in the picture. The numbers inside are per run and mean nothing.
        for seq, word in ((7, "一"), (8, "二"), (1, "三")):
            gw.event("chat", sessionKey=KEY, runId="r", seq=seq, state="delta", deltaText=word)
        gw.event("chat", sessionKey="agent:private:main", state="delta", deltaText=MARK, seq=9)
        gw.event("chat", state="delta", deltaText=MARK, seq=9)
        gw.event("chat", sessionKey=KEY, runId="r", seq=4, state="delta", deltaText="四")
        run = {"runId": "r", "text": "一二", "textThroughEventSeq": 2}
        return {"sessionId": "s1", "messages": [], "inFlightRun": run}

    gw.answers["chat.history"] = history
    first, *rest = follow(cfg, 3)
    assert first[0] == "talk" and first[1]["saying"] == "一二"
    assert [(k, d["add"]) for k, d in rest] == [("say", "三"), ("say", "四")]
    asked = {p.get("sessionKey", p.get("key")) for m, p in gw.calls if m != "connect"}
    assert asked == {KEY}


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
    monkeypatch.setattr(server._Handler, "timeout", 0.3)
    gw.answers["chat.history"] = {"messages": [answer("字" * 39_000) for _ in range(100)]}
    with socket.socket() as phone:
        phone.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)  # or it all fits here
        phone.settimeout(10)
        phone.connect(site.server.server_address[:2])
        phone.sendall(b"GET /api/chat HTTP/1.1\r\nHost: localhost\r\n\r\n")
        time.sleep(1)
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
    gw.event("chat", sessionKey=KEY, runId="r", seq=1, state="delta", deltaText="三")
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
