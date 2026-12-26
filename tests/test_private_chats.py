"""Private conversations are deleted after a limit, or at once (#154, ADR 0008). That the
words are really gone from OpenClaw is checked by scripts/e2e_private_chats.py."""

import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest

from ai_workbench.panel import chat
from ai_workbench.panel.gateway import GatewayError, Refused
from ai_workbench.scopes.__main__ import main as scopes_main
from ai_workbench.scopes.audit import audit
from ai_workbench.scopes.render import render
from ai_workbench.secretary import private_chats, sources
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig

NOW = datetime(2026, 12, 26, 4, 0, tzinfo=UTC)


def row(key, days, **more):
    at = (NOW - timedelta(days=days)).timestamp() * 1000
    return {"key": key, "sessionId": f"id-{key}", "lastActivityAt": at, "createdAt": at} | more


class OpenClaw:
    """Lists what it holds, whatever agent is asked for, to see that nothing else goes."""

    def __init__(self, *live, archived=(), stuck=()):
        self.lists = {False: list(live), True: list(archived)}
        self.stuck, self.done = stuck, []

    def call(self, method, params):
        if method == "sessions.list":
            rows = self.lists[params["archived"]]
            return {"sessions": rows[params["offset"] : params["offset"] + params["limit"]]}
        key = params.get("key") or params["sessionKey"]
        if key in self.stuck:
            raise Refused({"code": "INVALID_REQUEST"})
        self.done.append((method, key))
        return {"ok": True}


@pytest.fixture
def cfg(tmp_path):
    return SecretaryConfig(state_dir=str(tmp_path), private_keep_days=30)


def test_only_private_ones_past_the_limit_go(cfg):
    claw = OpenClaw(
        row("agent:private:panel-1", 31),
        row("agent:private:panel-2", 29.9),
        row("agent:main:main", 400),
        row("agent:private2:x", 400),
        archived=[row("agent:private:old", 90)],
    )
    assert private_chats.expire(claw.call, cfg, NOW) == (2, 0)
    assert claw.done == [
        ("sessions.delete", "agent:private:old"),
        ("sessions.delete", "agent:private:panel-1"),
    ]


def test_an_old_conversation_that_is_still_used_stays_and_so_does_one_without_a_time(cfg):
    used = row("agent:private:a", 90, lastInteractionAt=NOW.timestamp() * 1000)
    unknown = {"key": "agent:private:b", "sessionId": "b"}
    claw = OpenClaw(used, unknown)
    assert private_chats.expire(claw.call, cfg, NOW) == (0, 0) and claw.done == []


def test_the_main_one_is_emptied_because_openclaw_does_not_delete_it(cfg):
    claw = OpenClaw(row("agent:private:main", 31))
    assert private_chats.expire(claw.call, cfg, NOW) == (1, 0)
    assert [m for m, _ in claw.done] == ["chat.inject", "sessions.compact"]
    claw = OpenClaw(row("agent:private:main", 31, hasMessages=False))
    assert private_chats.expire(claw.call, cfg, NOW) == (0, 0)


def test_one_that_cannot_go_does_not_stop_the_others(cfg):
    claw = OpenClaw(
        row("agent:private:a", 50), row("agent:private:b", 40), stuck=["agent:private:a"]
    )
    assert private_chats.expire(claw.call, cfg, NOW) == (1, 1)


def test_more_than_one_page_is_read(cfg):
    many = [row(f"agent:private:n{n}", 40) for n in range(private_chats.PAGE + 5)]
    assert private_chats.expire(OpenClaw(*many).call, cfg, NOW)[0] == len(many)


def test_delete_this_now(cfg):
    claw = OpenClaw(row("agent:private:a", 0), row("agent:private:b", 0), row("agent:main:c", 0))
    assert private_chats.forget_now(claw.call, cfg, "agent:private:a") == 1
    assert claw.done == [("sessions.delete", "agent:private:a")]
    with pytest.raises(private_chats.PrivateChatsError):  # never a general one
        private_chats.forget_now(claw.call, cfg, "agent:main:c")
    assert private_chats.forget_now(claw.call, cfg) == 2


@pytest.mark.parametrize("name", ["main", "", "Private", "a:b", None])
def test_the_everyday_agent_is_never_the_private_one(cfg, name):
    cfg.private_agent = name
    with pytest.raises(private_chats.PrivateChatsError):
        private_chats.expire(OpenClaw(row("agent:main:main", 99)).call, cfg, NOW)


@pytest.mark.parametrize("days", [-1, True, "30", float("nan"), 99999])
def test_a_wrong_limit_deletes_nothing(cfg, days):
    cfg.private_keep_days = days
    with pytest.raises(private_chats.PrivateChatsError):
        private_chats.expire(OpenClaw(row("agent:private:a", 99)).call, cfg, NOW)


# --- from the command line and once a day ------------------------------------------------


class Clock:
    def now(self):
        return NOW


@pytest.fixture
def claw(monkeypatch):
    it = OpenClaw(row("agent:private:a", 40))

    @contextmanager
    def connect(cfg, scopes, wait_s):
        if it.stuck == "down":
            raise GatewayError("no answer")
        yield it

    monkeypatch.setattr(chat, "_gateway", connect)
    return it


def test_off_by_default_and_then_nothing_is_asked(tmp_path, claw):
    cfg = SecretaryConfig(state_dir=str(tmp_path))
    assert not private_chats.due(cfg, NOW)
    assert run(["private", "expire"], Clock(), cfg)[0] == 0 and claw.done == []


def test_once_a_day_and_again_after_a_failure(cfg, claw):
    assert private_chats.due(cfg, NOW)
    assert run(["private", "expire"], Clock(), cfg)[0] == 0 and len(claw.done) == 1
    assert not private_chats.due(cfg, NOW + timedelta(hours=1))
    assert private_chats.due(cfg, NOW + timedelta(days=1))
    claw.stuck = "down"
    assert run(["private", "expire"], Clock(), cfg)[0] == 1
    assert private_chats.due(cfg, NOW + timedelta(minutes=30))


def test_the_owner_is_told_when_it_has_not_worked_for_days(cfg, claw):
    claw.stuck = "down"
    run(["private", "expire"], Clock(), cfg)
    assert sources.private_kept(None, cfg, NOW + timedelta(days=2)) == []
    later = sources.private_kept(None, cfg, NOW + timedelta(days=4))
    assert "私密對話" in later[0].title and "agent:" not in later[0].title


def test_forget_needs_to_say_which(cfg, claw):
    assert run(["private", "forget"], Clock(), cfg)[0] == 1
    assert run(["private", "forget", "agent:private:a", "--all"], Clock(), cfg)[0] == 1
    assert claw.done == []
    assert run(["private", "forget", "--all"], Clock(), cfg)[0] == 0 and len(claw.done) == 1


def test_the_audit_says_when_no_limit_is_set(tmp_path, capsys):
    ours = render(str(tmp_path / "g"), str(tmp_path / "p"))
    rules = [f.rule for f in audit(ours, keep_days=30)]
    assert "retention" not in rules
    assert "retention" in [f.rule for f in audit(ours, keep_days=0)]
    del ours["session"]
    assert "retention" in [f.rule for f in audit(ours, keep_days=30)]
    live, toml = tmp_path / "live.json", tmp_path / "s.toml"
    live.write_text(json.dumps(ours), encoding="utf-8")
    toml.write_text("[private]\nprivate_keep_days = 0\n", encoding="utf-8")
    scopes_main(["audit", "--from-json", str(live), "--secretary", str(toml)])
    assert capsys.readouterr().out.count("retention") == 2
