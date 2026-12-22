"""One result, one phone push, whatever dies in between (#58, docs/proofs/outbox.md).

The kill tests end a real process (``os._exit``, no cleanup) at every step that leaves a
trace: each state save, the hand-off to OpenClaw and the push, before and after. ntfy is a
small local server with the two behaviours the design relies on: it keeps accepted
messages, and it returns them (with their ``sequence_id``) to a poll.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
import sys
import threading
import urllib.parse
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.doctor.system import CmdResult
from ai_workbench.secretary import engine, outbox, push
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.engine import State
from ai_workbench.secretary.notify import event_command

NOON = datetime(2026, 12, 11, 4, 0, tzinfo=UTC)  # 12:00 Taipei
MIN = timedelta(minutes=1)


class Sys:
    """OpenClaw takes the message; ``rc`` -2 = the call timed out."""

    def __init__(self, now=NOON, rc=0):
        self.t, self.rc, self.handed = now, rc, 0

    def now(self):
        return self.t

    def run(self, cmd, timeout_s, cwd=None):
        self.handed += 1
        return CmdResult(self.rc)


class Ntfy:
    """In-memory ntfy: ``mode`` ok | lost (accepted, answer lost) | down | refuse."""

    def __init__(self):
        self.got, self.mode, self.can_ask = [], "ok", True

    def send(self, url, data, headers, timeout_s):
        if self.mode == "down":
            raise OSError("offline")
        if self.mode == "refuse":
            return 429
        self.got.append(json.loads(data))
        if self.mode == "lost":
            raise TimeoutError
        return 200

    def fetch(self, url, headers, timeout_s):
        if not self.can_ask or self.mode == "down":
            raise OSError("offline")
        return "\n".join(json.dumps(m) for m in self.got).encode()


def _cfg(root: Path, server="https://ntfy.example") -> SecretaryConfig:
    cfg = SecretaryConfig(
        state_dir=str(root / "state"),
        commitments_file=str(root / "c.jsonl"),
        quota_ledger=str(root / "q.csv"),
        decisions_file=str(root / "d.jsonl"),
        work_file=str(root / "w.sqlite3"),
        github_enabled=False,
        ntfy_enabled=True,
        ntfy_server=server,
    )
    cfg.ntfy_topic = "t"
    return cfg


@pytest.fixture
def ntfy(monkeypatch):
    server = Ntfy()
    monkeypatch.setattr(push, "SEND", server.send)
    monkeypatch.setattr(push, "FETCH", server.fetch)
    return server


@pytest.fixture
def cfg(tmp_path):
    cfg = _cfg(tmp_path)
    _overdue(cfg)
    return cfg


def _overdue(cfg):  # overdue = urgent, so a check-in may interrupt for it
    run(["commit", "add", "回覆報價給王先生", "--due", "2026-12-11T10:00"], Sys(), cfg)


def _checkin(cfg, sys_):
    return json.loads(run(["checkin", "--notify"], sys_, cfg)[1])


def _state(cfg) -> State:
    return State.load(outbox.state_path(cfg))


def _reply_file(tmp_path, text="王先生的報價逾期了，推薦今天回"):
    path = tmp_path / "reply.md"
    path.write_text(text, encoding="utf-8")
    return str(path)


# --- order and states --------------------------------------------------------


def test_result_is_saved_before_the_push_and_told_after_it(cfg, ntfy, tmp_path, monkeypatch):
    seen = []

    def send(url, data, headers, timeout_s):
        state = _state(cfg)
        (info,) = state.pending.values()
        seen.append((info["result"], dict(state.told)))
        return ntfy.send(url, data, headers, timeout_s)

    monkeypatch.setattr(push, "SEND", send)
    batch = _checkin(cfg, Sys())["batch"]
    info = _state(cfg).pending[batch]  # claimed: nothing pushed, nothing told yet
    assert info["at"] and not info.get("result_at") and ntfy.got == []

    out = run(["reply", batch, "--file", _reply_file(tmp_path)], Sys(NOON + MIN), cfg)[1]
    assert "已存好並推播" in out
    assert seen == [("王先生的報價逾期了，推薦今天回", {})]
    state = _state(cfg)
    done = state.sent[batch]
    assert done["result_at"] and done["push_at"] and done["accepted_at"]
    assert set(state.told) == set(done["fps"]) and state.pending == {}


def test_nothing_is_told_while_the_push_is_not_accepted(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    for mode in ("down", "refuse"):
        ntfy.mode = mode
        assert "背景會再送" in run(["reply", batch], Sys(NOON + MIN), cfg)[1]
        assert _state(cfg).told == {} and batch in _state(cfg).pending
    ntfy.mode = "ok"
    outbox.flush(cfg, Sys(NOON + 5 * MIN))
    assert len(ntfy.got) == 1 and _state(cfg).told


def test_outbox_shows_the_states_and_the_text(cfg, ntfy, tmp_path):
    assert run(["outbox"], Sys(), cfg)[1] == "（最近沒有通知）"
    batch = _checkin(cfg, Sys())["batch"]
    assert "等代理寫好" in run(["outbox"], Sys(), cfg)[1]
    run(["reply", batch, "--file", _reply_file(tmp_path)], Sys(NOON + MIN), cfg)
    out = run(["outbox", "--last", "1"], Sys(), cfg)[1]
    assert "ntfy 已接受" in out and "推薦今天回" in out and "有沒有打開：不知道" in out


# --- kill a real process at every step ----------------------------------------

CHILD = """
import os, sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from test_outbox import Sys, _cfg
from ai_workbench.secretary import engine, push
from ai_workbench.secretary.cli import run
_, _, root, server, now, kill_at, *argv = sys.argv
left = int(kill_at)
def killable(real):
    def wrapped(*a, **k):
        for call in (lambda: None, lambda: real(*a, **k)):
            out = call()
            global left
            left -= 1
            if left == 0:
                os._exit(9)
        return out
    return wrapped
engine.State.save = killable(engine.State.save)
push.SEND = killable(push.SEND)
Sys.run = killable(Sys.run)
run(argv, Sys(datetime.fromisoformat(now)), _cfg(Path(root), server))
"""


@pytest.fixture
def server():
    got: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def _answer(self, body: bytes):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            got.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self._answer(b"{}")

        def do_GET(self):
            url = urllib.parse.urlsplit(self.path)
            assert url.path == "/t/json" and "poll=1" in url.query
            self._answer("\n".join(json.dumps(m) for m in got).encode())

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}", got
    httpd.shutdown()
    httpd.server_close()


def _killed(cfg, root, now, kill_at, *argv) -> bool:
    cmd = [sys.executable, "-c", CHILD, str(Path(__file__).parent), str(root), cfg.ntfy_server]
    res = subprocess.run(  # noqa: S603 - our own interpreter and script
        [*cmd, now.isoformat(), str(kill_at), *argv], capture_output=True, text=True, timeout=60
    )
    assert res.returncode in (0, 9), res.stderr
    return res.returncode == 9


def _watch(cfg, start, rounds=6):
    """The watcher after a restart: a check-in every 30 min, the outbox every 2 min."""
    for k in range(rounds * 15):
        now = start + 2 * k * MIN
        if k % 15 == 0:
            _checkin(cfg, Sys(now))
        else:
            outbox.tend(cfg, Sys(now))


@pytest.mark.parametrize("kill_at", range(1, 7))
def test_killed_during_the_check_in(tmp_path, server, kill_at):
    # save, hand-off to OpenClaw; 5 and 6 are past the end: nothing is killed
    url, got = server
    cfg = _cfg(tmp_path, url)
    _overdue(cfg)
    assert _killed(cfg, tmp_path, NOON, kill_at, "checkin", "--notify") == (kill_at <= 4)
    _watch(cfg, NOON + 2 * MIN)
    assert len(got) == 1
    assert _state(cfg).told and not _state(cfg).pending


@pytest.mark.parametrize("kill_at", range(1, 10))
def test_killed_during_the_reply(tmp_path, server, kill_at):
    # save result, save "push begun", push, save "accepted"; 9 is past the end
    url, got = server
    cfg = _cfg(tmp_path, url)
    _overdue(cfg)
    batch = _checkin(cfg, Sys())["batch"]
    text = _reply_file(tmp_path)
    killed = _killed(cfg, tmp_path, NOON + MIN, kill_at, "reply", batch, "--file", text)
    assert killed == (kill_at <= 8)
    _watch(cfg, NOON + 2 * MIN)
    assert [m["sequence_id"] for m in got] == [batch]
    state = _state(cfg)
    assert state.told and not state.pending
    if kill_at >= 2:  # the result was saved: it is what `outbox` shows
        assert "推薦今天回" in state.sent[batch]["result"]


@pytest.mark.parametrize("kill_at", range(1, 7))
def test_killed_while_the_watcher_pushes(tmp_path, server, kill_at):
    # the reply never came: save "push begun", push, save "accepted"
    url, got = server
    cfg = _cfg(tmp_path, url)
    _overdue(cfg)
    _checkin(cfg, Sys())
    assert _killed(cfg, tmp_path, NOON + 30 * MIN, kill_at, "checkin", "--notify")
    _watch(cfg, NOON + 32 * MIN)
    assert len(got) == 1
    assert _state(cfg).told and not _state(cfg).pending


# --- any mix of faults --------------------------------------------------------


class Dead(BaseException):
    pass


@settings(max_examples=150, deadline=None)
@given(
    steps=st.lists(
        st.tuples(
            st.sampled_from(["reply", "flush", "checkin"]),
            st.sampled_from(["ok", "lost", "down", "refuse"]),
            st.integers(0, 8),  # die at this save/push boundary (0: do not)
            st.integers(0, 40),  # minutes until the next step
        ),
        max_size=12,
    )
)
def test_any_mix_of_faults_ends_in_exactly_one_push(tmp_path_factory, steps):
    cfg, ntfy, now = _cfg(tmp_path_factory.mktemp("o")), Ntfy(), NOON
    _overdue(cfg)
    left = 0

    def deadly(real):
        def wrapped(*a, **k):
            nonlocal left
            for call in (lambda: None, lambda: real(*a, **k)):
                out = call()
                left -= 1
                if left == 0:
                    raise Dead
            return out

        return wrapped

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(push, "SEND", deadly(ntfy.send))
        mp.setattr(push, "FETCH", ntfy.fetch)
        mp.setattr(engine.State, "save", deadly(engine.State.save))
        batch = _checkin(cfg, Sys())["batch"]
        for what, mode, die_at, wait in steps:
            ntfy.mode, left = mode, die_at
            argv = {"reply": ["reply", batch], "checkin": ["checkin", "--notify"]}.get(what)
            with contextlib.suppress(Dead):
                run(argv, Sys(now), cfg) if argv else outbox.flush(cfg, Sys(now))
            now += wait * MIN
        ntfy.mode, left = "ok", 0
        _watch(cfg, now)
    assert [m["sequence_id"] for m in ntfy.got] == [batch]
    assert _state(cfg).told and not _state(cfg).pending


def test_two_processes_push_once(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    jobs = [lambda: run(["reply", batch], Sys(NOON + MIN), cfg)] * 4
    jobs += [lambda: outbox.flush(cfg, Sys(NOON + 30 * MIN))] * 4
    threads = [threading.Thread(target=j) for j in jobs]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(ntfy.got) == 1


# --- when ntfy cannot say -------------------------------------------------------


def test_a_missing_message_counts_only_after_it_had_time_to_show(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    ntfy.mode = "lost"
    run(["reply", batch], Sys(NOON + MIN), cfg)
    kept, ntfy.got, ntfy.mode = ntfy.got, [], "ok"  # accepted, not visible to a poll yet
    assert outbox.flush(cfg, Sys(NOON + 2 * MIN)) == [] and ntfy.got == []
    ntfy.got = kept
    assert outbox.flush(cfg, Sys(NOON + 4 * MIN)) == [batch] and len(ntfy.got) == 1


def test_if_ntfy_cannot_be_asked_the_repeat_replaces_the_first(cfg, ntfy):
    """The stated limit: never lost, and a repeat has the same id, so the phone shows one."""
    batch = _checkin(cfg, Sys())["batch"]
    ntfy.mode = "lost"
    run(["reply", batch], Sys(NOON + MIN), cfg)
    ntfy.mode, ntfy.can_ask = "ok", False
    assert outbox.flush(cfg, Sys(NOON + 30 * MIN)) == []
    assert outbox.flush(cfg, Sys(NOON + 62 * MIN)) == [batch]
    assert [m["sequence_id"] for m in ntfy.got] == [batch, batch]


def test_a_refusal_does_not_hide_an_earlier_push_without_an_answer(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    ntfy.mode = "lost"
    run(["reply", batch], Sys(NOON + MIN), cfg)
    ntfy.mode, ntfy.can_ask = "refuse", False
    outbox.flush(cfg, Sys(NOON + 62 * MIN))
    ntfy.mode, ntfy.can_ask = "ok", True
    assert outbox.flush(cfg, Sys(NOON + 64 * MIN)) == [batch] and len(ntfy.got) == 1


@pytest.mark.parametrize("answer", [b"<html>", b"[1]\n2", b"\xff"])
def test_odd_poll_answers_are_not_a_yes(cfg, monkeypatch, answer):
    monkeypatch.setattr(push, "FETCH", lambda *a: answer)
    assert not push.has(cfg, "b", NOON)


def test_sequence_ids_are_valid_for_ntfy(cfg, ntfy):
    import re

    batches = [_checkin(cfg, Sys())["batch"]]
    for kind in ("morning", "evening", "weekly"):
        run(["brief", "--kind", kind], Sys(), cfg)
    batches += _state(cfg).pending
    assert len(set(batches)) == 4
    assert all(re.fullmatch(r"[-_A-Za-z0-9]{1,64}", b) for b in batches)  # ntfy server.go


# --- humane details -------------------------------------------------------------


def test_no_reply_still_rings_after_ten_minutes_and_a_late_reply_adds_no_push(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    outbox.flush(cfg, Sys(NOON + 9 * MIN))
    assert ntfy.got == []
    outbox.flush(cfg, Sys(NOON + 10 * MIN))
    assert [m["message"] for m in ntfy.got] == [outbox.NOT_READY]
    assert "不會再推" in run(["reply", batch], Sys(NOON + 20 * MIN), cfg)[1]
    assert len(ntfy.got) == 1 and _state(cfg).sent[batch]["result_at"]


def test_a_late_push_does_not_ring_at_night(cfg, ntfy):
    evening = datetime(2026, 12, 11, 14, 58, tzinfo=UTC)  # 22:58 Taipei
    batch = _checkin(cfg, Sys(evening))["batch"]
    ntfy.mode = "down"
    run(["reply", batch], Sys(evening + MIN), cfg)
    ntfy.mode = "ok"
    outbox.flush(cfg, Sys(evening + 60 * MIN))
    assert ntfy.got == []
    outbox.flush(cfg, Sys(datetime(2026, 12, 12, 0, 0, tzinfo=UTC)))  # 08:00
    assert len(ntfy.got) == 1


def test_openclaw_timing_out_is_not_a_failed_hand_off(cfg, ntfy):
    batch = _checkin(cfg, Sys(rc=-2))["batch"]
    assert batch in _state(cfg).pending  # it may have it: not offered a second time
    assert _checkin(cfg, Sys(NOON + 5 * MIN))["fire"] is False


def test_asking_for_the_same_brief_again_rings_once(cfg, ntfy):
    run(["brief", "--kind", "morning"], Sys(), cfg)
    run(["brief", "--kind", "morning"], Sys(NOON + MIN), cfg)
    outbox.flush(cfg, Sys(NOON + 30 * MIN))
    assert len(ntfy.got) == 1


def test_an_unreadable_reply_file_changes_nothing(cfg, ntfy, tmp_path):
    batch = _checkin(cfg, Sys())["batch"]
    code, out = run(["reply", batch, "--file", str(tmp_path / "no.md")], Sys(), cfg)
    assert code == 1 and "讀不到" in out
    assert not _state(cfg).pending[batch].get("result_at") and ntfy.got == []


def test_without_phone_push_a_reply_is_enough(cfg, ntfy):
    cfg.ntfy_enabled = False
    batch = _checkin(cfg, Sys())["batch"]
    assert "已告知" in run(["reply", batch], Sys(NOON + MIN), cfg)[1]
    assert _state(cfg).told and ntfy.got == []


def test_a_long_list_never_cuts_off_how_to_report_back(cfg):
    last = "再執行：secretary reply checkin-1 --file checkin-1.md"
    text = event_command(cfg, "很長的事項\n" * 600 + last)[-1]
    assert len(text) <= 1500 and text.endswith(last)


def test_the_watcher_looks_after_a_waiting_push_between_check_ins(cfg, ntfy, monkeypatch):
    from ai_workbench.secretary import cli

    _checkin(cfg, Sys())
    clock = [0.0]
    monkeypatch.setattr(cli.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(cli.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
    sys_ = Sys()
    monkeypatch.setattr(sys_, "now", lambda: NOON + timedelta(seconds=clock[0]))
    cli._rest(sys_, cfg)
    assert clock[0] == 30 * 60 and len(ntfy.got) == 1
    assert _state(cfg).sent.popitem()[1]["accepted_at"] == (NOON + 10 * MIN).isoformat()


# --- finished work (#50): one push per delivery, inside the daily cap ------------


def _verified(cfg, now=NOON) -> str:
    out = run(["work", "add", "修好 MLAS 測試", "--check", "check --token abc"], Sys(now), cfg)[1]
    tid = out.split("：")[0].split()[-1]
    run(["work", "start", tid, "--executor", "codex"], Sys(now), cfg)
    run(["work", "executed", tid], Sys(now), cfg)
    assert run(["work", "verify", tid], Sys(now), cfg)[0] == 0
    return tid


def _deliver(cfg, tid, now=NOON):
    return run(["work", "deliver", tid, "--where", "https://example.com/pr/7"], Sys(now), cfg)


@pytest.fixture
def calm(tmp_path):
    return _cfg(tmp_path)  # nothing else to tell


def test_delivered_work_pushes_once_and_keeps_the_evidence_at_home(calm, ntfy):
    tid = _verified(calm)
    assert ntfy.got == []
    _deliver(calm, tid)
    _watch(calm, NOON + 2 * MIN)
    (sent,) = ntfy.got
    assert sent["title"] == f"祕書：{tid} 做好了，等你確認"
    assert "MLAS" not in json.dumps(sent, ensure_ascii=False) and "example" not in str(sent)
    text = run(["outbox", "--last", "1"], Sys(), calm)[1]
    assert "https://example.com/pr/7" in text and "第 1 項結束碼 0" in text
    assert "SHA-256" in text and "abc" not in text


@pytest.mark.parametrize("kill_at", range(1, 10))
def test_killed_while_delivering_work(tmp_path, server, kill_at):
    # save notice, save "push begun", push, save "accepted"; 9 is past the end. The
    # delivery itself is one SQLite transaction before all of these.
    url, got = server
    cfg = _cfg(tmp_path, url)
    tid = _verified(cfg)
    argv = ("work", "deliver", tid, "--where", "pr/7")
    assert _killed(cfg, tmp_path, NOON, kill_at, *argv) == (kill_at <= 8)
    _watch(cfg, NOON + 2 * MIN)
    assert len(got) == 1 and tid in got[0]["title"]


def test_work_never_exceeds_the_daily_cap_and_the_brief_has_the_rest(calm, ntfy):
    for _ in range(5):
        _deliver(calm, _verified(calm))
    _watch(calm, NOON + 2 * MIN)
    assert len(ntfy.got) == calm.max_interrupts_per_day == 3
    assert run(["brief"], Sys(NOON + 60 * MIN), calm)[1].count("做好了，等你確認") == 5


def test_urgent_items_and_work_share_one_budget(cfg, ntfy):
    cfg.max_interrupts_per_day = 1
    batch = _checkin(cfg, Sys())["batch"]
    run(["reply", batch], Sys(NOON + MIN), cfg)
    _deliver(cfg, _verified(cfg))
    _watch(cfg, NOON + 2 * MIN)
    assert [m["sequence_id"] for m in ntfy.got] == [batch]


@pytest.mark.parametrize(
    "done, first_look",
    [
        (datetime(2026, 12, 11, 17, 0, tzinfo=UTC), 0),  # 01:00: quiet hours
        (datetime(2026, 12, 11, 12, 0, tzinfo=UTC), 62),  # 20:00, laptop back after 21:00 brief
    ],
)
def test_work_the_brief_covers_is_not_pushed(calm, ntfy, monkeypatch, done, first_look):
    tid = _verified(calm, done)
    monkeypatch.setattr(outbox, "announce_work", lambda *a: None)  # killed right after deliver
    _deliver(calm, tid, done)
    monkeypatch.undo()
    monkeypatch.setattr(push, "SEND", ntfy.send)
    outbox.tend(calm, Sys(done + first_look * MIN))
    assert ntfy.got == []


def test_accepted_work_is_not_announced(calm, ntfy):
    calm.ntfy_enabled = False
    tid = _verified(calm)
    _deliver(calm, tid)
    run(["work", "accept", tid, "--ref", "chat"], Sys(), calm)
    calm.ntfy_enabled = True
    outbox.tend(calm, Sys(NOON + MIN))
    assert ntfy.got == []


def test_a_broken_work_record_does_not_stop_other_pushes(cfg, ntfy):
    Path(cfg.work_file).write_text("not a database", encoding="utf-8")
    batch = _checkin(cfg, Sys())["batch"]
    run(["reply", batch], Sys(NOON + MIN), cfg)
    outbox.tend(cfg, Sys(NOON + 2 * MIN))
    assert len(ntfy.got) == 1
