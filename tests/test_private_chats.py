"""Private conversations are deleted after a limit, or at once (#154, ADR 0008). That the
words are really gone from OpenClaw is checked by scripts/e2e_private_chats.py."""

import json
import os
import sqlite3
from contextlib import closing, contextmanager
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
    times = {"lastActivityAt": at, "createdAt": at, "updatedAt": int(at)}
    return {"key": key, "sessionId": f"id-{key}"} | times | more


class OpenClaw:
    """Lists what it holds, whatever agent is asked for, to see that nothing else goes."""

    def __init__(self, *live, archived=(), stuck=()):
        self.lists = {False: list(live), True: list(archived)}
        self.stuck, self.done, self.asked = stuck, [], []
        self.path = ""

    def call(self, method, params):
        if method == "sessions.list":
            rows = self.lists[params["archived"]]
            page = rows[params["offset"] : params["offset"] + params["limit"]]
            return {"sessions": page, "path": self.path}
        key = params.get("key") or params["sessionKey"]
        if key in self.stuck:
            raise Refused({"code": "INVALID_REQUEST"})
        self.done.append((method, key))
        self.asked.append(params)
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
    unknown = {"key": "agent:private:b", "sessionId": "b", "createdAt": 1.6e12}
    changed = unknown | {"key": "agent:private:c", "updatedAt": NOW.timestamp() * 1000}
    claw = OpenClaw(used, unknown, changed)
    assert private_chats.expire(claw.call, cfg, NOW) == (0, 0) and claw.done == []


def test_the_main_one_is_emptied_because_openclaw_does_not_delete_it(cfg):
    claw = OpenClaw(row("agent:private:main", 31))
    assert private_chats.expire(claw.call, cfg, NOW) == (1, 0)
    assert [m for m, _ in claw.done] == ["chat.inject", "sessions.compact"]
    claw = OpenClaw(row("agent:private:main", 31, hasMessages=False))
    assert private_chats.expire(claw.call, cfg, NOW) == (0, 0)


def test_one_that_is_used_again_meanwhile_stays(cfg):
    claw = OpenClaw(row("agent:private:a", 31), row("agent:private:main", 31))

    def call(method, params):
        got = claw.call(method, params)
        if method == "sessions.list" and params["archived"]:  # right after the list was read
            claw.lists[False][1] = row("agent:private:main", 0)
        return got

    assert private_chats.expire(call, cfg, NOW) == (1, 0)
    assert claw.done == [("sessions.delete", "agent:private:a")]
    # OpenClaw itself compares this one
    assert claw.asked[0]["expectedSessionUpdatedAt"] == row("agent:private:a", 31)["updatedAt"]


@pytest.fixture
def packed(tmp_path):
    """OpenClaw's folder of the private agent, with one packed conversation it still has."""
    home = tmp_path / "agents" / "private"
    (home / "agent").mkdir(parents=True)
    (home / "sessions" / "cold").mkdir(parents=True)
    db = home / "agent" / "openclaw-agent.sqlite"
    with closing(sqlite3.connect(db)) as con, con:
        con.execute("create table session_transcript_cold_archives (archive_name text)")
        con.execute("create table session_transcript_cold_archive_chunks (archive_name text)")
        con.execute("insert into session_transcript_cold_archives values (?)", (name("a"),))
        con.execute("insert into session_transcript_cold_archive_chunks values (?)", (name("b"),))
    return db


def name(letter):
    return letter * 64 + ".jsonl.zst"


def pack(db, file, hours):
    path = db.parents[1] / "sessions" / "cold" / file
    path.write_bytes(b"x")
    at = (NOW - timedelta(hours=hours)).timestamp()
    os.utime(path, (at, at))
    return path


def test_packed_files_of_deleted_conversations_go(cfg, packed):
    claw = OpenClaw()
    claw.path = str(packed)
    kept = [pack(packed, name("a"), 99), pack(packed, name("b"), 99), pack(packed, "notes", 99)]
    gone, new = pack(packed, name("c"), 99), pack(packed, name("d"), 0.5)
    half = pack(packed, name("e") + ".0a1b-2c.tmp", 99)
    assert private_chats.sweep(claw.call, cfg, NOW) == (1, 0)  # the new one waits
    assert all(f.exists() for f in [*kept, new]) and not gone.exists() and not half.exists()


@pytest.mark.parametrize("path", ["", "/x/agents/main/agent/openclaw-agent.sqlite", "(multiple)"])
def test_no_packed_file_goes_when_the_folder_is_not_the_private_one(cfg, path):
    claw = OpenClaw()
    claw.path = path
    with pytest.raises(private_chats.PrivateChatsError):
        private_chats.sweep(claw.call, cfg, NOW)


def test_no_packed_file_goes_when_the_database_cannot_tell(cfg, packed):
    claw = OpenClaw()
    claw.path = str(packed)
    file = pack(packed, name("c"), 99)
    with closing(sqlite3.connect(packed)) as con, con:
        con.execute("drop table session_transcript_cold_archives")
    with pytest.raises(private_chats.PrivateChatsError):
        private_chats.sweep(claw.call, cfg, NOW)
    assert file.exists()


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
def claw(monkeypatch, packed):
    it = OpenClaw(row("agent:private:a", 40))
    it.path = str(packed)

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


def test_what_went_is_said_even_when_the_packed_files_cannot_be_looked_at(cfg, claw):
    claw.path = "/elsewhere"
    code, text = run(["private", "expire"], Clock(), cfg)
    assert code == 1 and "刪掉 1 段" in text and "壓縮檔" in text
    assert not private_chats.last(cfg)["ok"]


def test_a_packed_file_that_stays_is_not_called_done(cfg, claw, packed, monkeypatch):
    pack(packed, name("d"), 0.5)
    code, text = run(["private", "expire"], Clock(), cfg)
    assert code == 0 and "還有 1 個新的壓縮檔" in text
    pack(packed, name("d"), 99)

    def held(self):
        raise PermissionError

    monkeypatch.setattr(private_chats.Path, "unlink", held)
    code, text = run(["private", "forget", "--all"], Clock(), cfg)
    assert code == 1 and "還有 1 個壓縮檔刪不掉" in text
    assert run(["private", "expire"], Clock(), cfg)[0] == 1
    assert not private_chats.last(cfg)["ok"]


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
    assert [f.rule for f in audit(ours, keep_days=30)].count("retention") == 2
    assert "retention" not in [f.rule for f in audit(ours)]  # no limit is known
    live, toml = tmp_path / "live.json", tmp_path / "s.toml"
    live.write_text(json.dumps(ours), encoding="utf-8")
    toml.write_text("[private]\nprivate_keep_days = 30\n", encoding="utf-8")
    scopes_main(["audit", "--from-json", str(live), "--secretary", str(toml)])
    assert capsys.readouterr().out.count("retention") == 2
