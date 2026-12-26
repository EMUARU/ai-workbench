"""The private chat in the panel (#154, ADR 0034): who gets in, for how long, and that it
reaches private conversations only. In a browser with a fingerprint and a real OpenClaw:
scripts/e2e_panel_private.py."""

import base64
import http.client
import json
import threading
import uuid
from datetime import UTC, datetime

import pytest
from fake_gateway import FakeGateway

from ai_workbench.panel import chat, private, server
from ai_workbench.panel.chat import ChatError
from ai_workbench.secretary import backup, private_chats
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig

PIN = "246813"
SECRET = base64.b64encode(b"s" * 32).decode()
KEY = {"id": "A" * 22, "salt": base64.b64encode(b"t" * 32).decode(), "secret": SECRET}


class Time:
    t = 1000.0

    def __call__(self):
        return self.t


class Clock:
    def now(self):
        return datetime(2026, 12, 26, tzinfo=UTC)


@pytest.fixture
def gw():
    fake = FakeGateway()
    fake.answers["chat.history"] = {"sessionId": "s1", "messages": []}
    fake.answers["chat.send"] = fake.answers["chat.abort"] = {}
    fake.answers["sessions.delete"] = {}
    yield fake
    fake.close()


@pytest.fixture
def cfg(gw, tmp_path):
    path = tmp_path / "openclaw.json"
    path.write_text(json.dumps({"gateway": {"port": gw.port, "auth": {"token": "t0ken"}}}))
    return SecretaryConfig(
        openclaw_config=str(path), state_dir=str(tmp_path / "state"), panel_chat=True,
        panel_private="lock",
    )  # fmt: skip


@pytest.fixture
def time():
    return Time()


@pytest.fixture
def room(cfg, time):
    return private.Room(cfg, time, time)


def asked(gw, method):
    return [params for name, params in gw.calls if name == method]


def why(act, *body):
    with pytest.raises(ChatError) as e:
        act(*body)
    return e.value.why


# --- getting in -----------------------------------------------------------------------------


def test_the_first_visit_chooses_the_pin_and_only_its_hash_is_kept(room, cfg):
    assert room.ask()["set"] is False
    assert why(room.open, {"pin": PIN}) == "short" and why(room.open, {"new": "12345"}) == "short"
    assert room.open({"new": PIN})["minutes"] == 15
    kept = (private.Path(cfg.state_dir) / private.FILE).read_text()
    assert PIN not in kept and room.ask()["set"] is True
    assert why(room.open, {"new": "999999"}) == "bad"  # chosen once
    assert why(room.open, {"pin": "999999"}) == "wrong" and room.open({"pin": PIN})["token"]


def test_wrong_pins_wait_longer_and_longer_also_after_a_restart(room, cfg, time):
    room.open({"new": PIN})
    assert [why(room.open, {"pin": "x" * 6}) for _ in range(6)] == ["wrong"] * 5 + ["wait"]
    room = private.Room(cfg, time, time)
    assert why(room.open, {"pin": PIN}) == "wait" and room.ask()["seconds"] == 60
    time.t += 61
    assert why(room.open, {"pin": "x" * 6}) == "wrong"
    time.t += 61
    assert why(room.open, {"pin": PIN}) == "wait"  # two minutes now
    time.t += 60
    assert room.open({"pin": PIN})["token"]
    assert why(room.open, {"pin": "x" * 6}) == "wrong" and room.open({"pin": PIN})  # from zero


def test_many_guesses_at_once_are_counted_one_by_one(room):
    room.open({"new": PIN})
    said = []

    def guess():
        try:
            room.open({"pin": "x" * 6})
        except ChatError as exc:
            said.append(exc.why)

    threads = [threading.Thread(target=guess) for _ in range(12)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(said) == ["wait"] * 7 + ["wrong"] * 5


def test_a_fingerprint_needs_the_pin_first_and_opens_also_while_the_pin_waits(room, cfg):
    assert why(room.key, KEY) == "locked"
    token = room.open({"new": PIN})["token"]
    assert room.key(KEY | {"token": token}) == {}
    assert room.ask()["keys"] == [{"id": KEY["id"], "salt": KEY["salt"]}]
    assert SECRET not in (private.Path(cfg.state_dir) / private.FILE).read_text()
    for _ in range(5):
        why(room.open, {"pin": "x" * 6})
    assert room.open({"secret": SECRET})["token"]
    other = base64.b64encode(b"u" * 32).decode()
    assert why(room.open, {"secret": other}) == "wrong"
    assert why(room.open, {"secret": "x"}) == "bad"


def test_a_new_pin_needs_the_old_one_and_ends_other_visits_and_fingerprints(room):
    here, there = room.open({"new": PIN})["token"], room.open({"pin": PIN})["token"]
    room.key(KEY | {"token": here})
    assert why(room.pin, {"token": here, "pin": "x" * 6, "new": "777777"}) == "wrong"
    assert why(room.pin, {"token": here, "pin": PIN, "new": "7"}) == "short"
    assert room.pin({"token": here, "pin": PIN, "new": "777777"}) == {}
    assert why(room.touch, {"token": there}) == "locked" and room.touch({"token": here}) == {}
    assert why(room.open, {"secret": SECRET}) == "wrong"
    assert why(room.open, {"pin": PIN}) == "wrong" and room.open({"pin": "777777"})


@pytest.mark.parametrize("text", ["", "\xff\xfe", "{}", '{"pin": null}', "[1]"])
def test_a_damaged_lock_stays_shut(room, cfg, text):
    room.open({"new": PIN})
    file = private.Path(cfg.state_dir) / private.FILE
    file.write_bytes(
        text.encode("latin-1") if text else file.read_bytes().replace(b'"salt": "', b'"salt": "x')
    )
    assert why(room.open, {"new": "999999"}) == "broken" and why(room.ask) == "broken"


def test_the_owner_can_reset_it_on_the_laptop_and_it_is_not_uploaded(room, cfg):
    room.open({"new": PIN})
    assert run(["private", "reset-pin"], Clock(), cfg)[0] == 0
    assert room.ask()["set"] is False
    assert private.FILE in backup.AT_HOME


def test_without_a_lock_a_tap_is_enough(cfg):
    cfg.panel_private = "confirm"
    room = private.Room(cfg)
    assert room.ask() == {"how": "confirm"} and room.open({})["token"]


# --- while inside ---------------------------------------------------------------------------


def test_it_closes_after_a_while_without_a_touch(room, time, gw):
    token = {"token": room.open({"new": PIN})["token"]}
    time.t += 14 * 60
    assert room.touch(token) == {}
    time.t += 14 * 60
    assert room.touch(token) == {}
    time.t += 14 * 60
    room.send(said(**token))  # the page repeats this by itself
    time.t += 60
    assert why(room.touch, token) == "locked"


@pytest.mark.parametrize("act", ["send", "stop", "past", "go", "forget", "pin", "key", "touch"])
@pytest.mark.parametrize("token", [{}, {"token": ""}, {"token": None}, {"token": ["x"]}])
def test_nothing_is_answered_without_a_pass(room, gw, act, token):
    room.open({"new": PIN})
    assert why(getattr(room, act), token) == "locked" and gw.calls == []


def test_leaving_ends_it(room):
    token = {"token": room.open({"new": PIN})["token"]}
    room.lock(token)
    assert why(room.touch, token) == "locked"


def test_the_stream_ends_with_the_visit_and_does_not_keep_it_open(room, time, gw):
    token = {"token": room.open({"new": PIN})["token"]}
    stream = room.follow(token, 60)
    assert next(stream)[0] == "talk"
    time.t += 15 * 60
    gw.event("session.message", sessionKey=asked(gw, "chat.history")[-1]["sessionKey"])
    assert list(stream) == [("locked", {})]


# --- which conversation ---------------------------------------------------------------------


def said(text="嗨", **more):
    return {"id": uuid.uuid4().hex, "text": text, "session": ""} | more


def test_each_visit_is_a_new_private_conversation_whatever_the_phone_says(room, gw):
    first = room.open({"new": PIN})["token"]
    second = room.open({"pin": PIN})["token"]
    room.send(said(token=first, card="C1226-1", sessionKey="agent:main:main"))
    room.send(said(token=first))
    room.send(said(token=second))
    keys = [p["sessionKey"] for p in asked(gw, "chat.send")]
    assert keys[0] == keys[1] != keys[2]
    assert all(k.startswith("agent:private:panel-") for k in keys)


def listed(gw, *keys):
    rows = [
        {"key": k, "sessionId": k[-1], "lastActivityAt": 1e12 + n, "lastMessagePreview": f"t{n}"}
        for n, k in enumerate(keys)
    ]
    gw.answers["sessions.list"] = lambda p: {"sessions": [] if p["archived"] else rows}


def test_earlier_ones_can_be_opened_and_deleted_by_a_name_that_says_nothing(room, gw):
    listed(gw, "agent:private:a", "agent:private:b", "agent:main:main")
    token = {"token": room.open({"new": PIN})["token"]}
    items = room.past(token)["items"]
    assert [i["title"] for i in items] == ["t1", "t0"] and "agent" not in json.dumps(items)
    room.go(token | {"id": items[1]["id"]})
    room.send(said(**token))
    assert asked(gw, "chat.send")[-1]["sessionKey"] == "agent:private:a"
    room.forget(token | {"id": items[0]["id"]})
    assert [p["key"] for p in asked(gw, "sessions.delete")] == ["agent:private:b"]
    room.forget(token)  # the open one; what comes next is a new conversation
    assert asked(gw, "sessions.delete")[-1]["key"] == "agent:private:a"
    room.send(said(**token))
    assert asked(gw, "chat.send")[-1]["sessionKey"].startswith("agent:private:panel-")


@pytest.mark.parametrize("name", ["agent:main:main", "x", 3, ["x"]])
def test_no_other_name_opens_or_deletes_anything(room, gw, name):
    listed(gw, "agent:private:a", "agent:main:main")
    token = {"token": room.open({"new": PIN})["token"], "id": name}
    assert why(room.go, token) == "gone" and why(room.forget, token) == "gone"
    assert asked(gw, "sessions.delete") == []


# --- settings and the web server ------------------------------------------------------------


@pytest.mark.parametrize(
    "bad",
    [{"panel_private": "yes"}, {"panel_private": True}, {"panel_private_leave_min": 0},
     {"panel_private_leave_min": "15"}, {"panel_chat": False}, {"private_agent": "main"}],
)  # fmt: skip
def test_settings_that_cannot_work_are_refused(cfg, bad):
    server.check(cfg)
    for name, value in bad.items():
        setattr(cfg, name, value)
    with pytest.raises(ValueError, match="pan|priv"):
        server.check(cfg)


@pytest.fixture
def site(cfg):
    srv = server.make(cfg, 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def post(act, body, **headers):
        con = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
        heads = {"Content-Type": "application/json", "X-Panel": "1"} | headers
        con.request("POST", f"/api/private/{act}", json.dumps(body), heads)
        res = con.getresponse()
        got = res.status, res.read()
        con.close()
        return got

    yield post
    srv.shutdown()
    srv.server_close()


def test_the_page_can_get_in_and_talk(site, gw):
    status, body = site("open", {"new": PIN})
    token = json.loads(body)["token"]
    assert status == 200 and site("send", said(token=token))[0] == 200
    assert asked(gw, "chat.send")[0]["message"] == "嗨"
    assert b"locked" in site("follow", {"token": "x"})[1]
    assert json.loads(site("touch", {"token": "x"})[1])["why"] == "locked"


def test_another_site_or_person_is_not_let_in(site):
    assert site("ask", {}, **{"X-Panel": "0"})[0] == 403
    assert (
        site("ask", {}, **{"Tailscale-User-Login": "x@example.com", "Host": "a.ts.net"})[0] == 403
    )


def test_off_means_that_it_is_not_there(cfg, site):
    cfg.panel_private = "off"
    assert site("ask", {})[0] == 405


def test_the_everyday_chat_still_refuses_a_private_conversation(cfg):
    cfg.panel_chat_session = "agent:private:main"
    with pytest.raises(ValueError, match="私密"):
        chat.check(cfg)
    assert private_chats._agent(SecretaryConfig()) == "private"
