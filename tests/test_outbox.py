"""One result, one phone push, whatever dies in between (#58, docs/proofs/outbox.md).

The kill tests end a real process (``os._exit``, no cleanup) at every step that leaves a
trace: each state save, the hand-off to OpenClaw and the push, before and after. ntfy is a
small local server with the two behaviours the design relies on: it keeps accepted
messages, and it returns them (with their ``sequence_id``) to a poll.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.parse
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from ai_workbench.doctor.system import CmdResult
from ai_workbench.secretary import cli as cli_module
from ai_workbench.secretary import engine, outbox, prep, push
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.engine import State
from ai_workbench.secretary.notify import event_command
from ai_workbench.secretary.work import WorkStore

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
            state = _state(cfg)
            if k and state.told and not state.pending:
                return  # a check-in found nothing to add: the rest would be the same
        else:
            outbox.tend(cfg, Sys(now))


@pytest.mark.parametrize("kill_at", range(1, 9))
def test_killed_during_the_check_in(tmp_path, server, kill_at):
    # save "looking since", save, hand-off to OpenClaw; 7 and 8 are past the end
    url, got = server
    cfg = _cfg(tmp_path, url)
    _overdue(cfg)
    assert _killed(cfg, tmp_path, NOON, kill_at, "checkin", "--notify") == (kill_at <= 6)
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


@settings(max_examples=100, deadline=None)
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


def test_processes_running_at_the_same_time_push_once(tmp_path, server):
    url, got = server
    cfg = _cfg(tmp_path, url)
    _overdue(cfg)
    batch = _checkin(cfg, Sys())["batch"]
    head = [sys.executable, "-c", CHILD, str(Path(__file__).parent), str(tmp_path), url]
    now = (NOON + 12 * MIN).isoformat()  # both the reply and the 10-minute push are due
    procs = [
        subprocess.Popen([*head, now, "0", *argv])  # noqa: S603
        for argv in [("reply", batch), ("checkin", "--notify")] * 3
    ]
    assert [p.wait(timeout=60) for p in procs] == [0] * 6
    assert [m["sequence_id"] for m in got] == [batch]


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


def test_the_watcher_pushes_while_it_reads_usage(cfg, ntfy, monkeypatch):
    """Reading usage can take 10 minutes; the push has its own thread (review 13)."""
    from ai_workbench.secretary import cli

    batch, seen = _checkin(cfg, Sys())["batch"], []

    class Stop(BaseException):
        pass

    def slow_refresh(*a, **k):
        for _ in range(200):
            if _state(cfg).sent.get(batch):
                seen.append(True)
                break
            real_sleep(0.05)
        raise Stop

    real_sleep = cli.time.sleep
    monkeypatch.setattr(cli, "FLUSH_EVERY_S", 0.05)
    monkeypatch.setattr(cli, "refresh_usage", slow_refresh)
    ntfy.mode = "refuse"  # the check-in at the start of the round cannot push it
    sys_ = Sys(NOON + 10 * MIN)
    real_poll = cli.poll_platform_activity

    def poll(*a):
        ntfy.mode = "ok"
        sys_.t += 3 * MIN  # past the wait after a refusal
        return real_poll(*a)

    monkeypatch.setattr(cli, "poll_platform_activity", poll)
    with pytest.raises(Stop):
        run(["watch"], sys_, cfg)
    assert seen and len(ntfy.got) == 1


# --- found in the GPT review of #110 --------------------------------------------


def test_a_failed_hand_off_does_not_forget_a_push_that_has_begun(cfg, ntfy, monkeypatch):
    """1: the slow hand-off fails while the 10-minute push is on its way."""
    batch = _checkin(cfg, Sys())["batch"]

    def send(*a):
        outbox._edit(cfg, lambda sec: sec.withdraw(batch, NOON + 11 * MIN))
        return ntfy.send(*a)

    monkeypatch.setattr(push, "SEND", send)
    outbox.flush(cfg, Sys(NOON + 11 * MIN))
    assert batch in _state(cfg).sent and _state(cfg).told
    _watch(cfg, NOON + 12 * MIN)
    assert len(ntfy.got) == 1


def test_an_empty_second_brief_does_not_remove_the_first(cfg, ntfy):
    """2: nothing replaces a brief that is owed except one that is owed too."""
    run(["brief"], Sys(), cfg)
    run(["commit", "done", "C1211-1"], Sys(), cfg)
    assert "沒有事項" in run(["brief"], Sys(NOON + MIN), cfg)[1]
    outbox.flush(cfg, Sys(NOON + 11 * MIN))
    assert len(ntfy.got) == 1


def test_the_wait_counts_from_the_end_of_an_attempt(cfg, ntfy, monkeypatch):
    """3: 15 s of trying are not part of the two minutes."""
    batch, sys_ = _checkin(cfg, Sys())["batch"], Sys(NOON + MIN)

    def slow(*a):
        sys_.t += timedelta(seconds=100)
        raise TimeoutError

    monkeypatch.setattr(push, "SEND", slow)
    run(["reply", batch], sys_, cfg)
    monkeypatch.setattr(push, "SEND", ntfy.send)
    sys_.t = NOON + 3 * MIN  # 2 min after the start, 20 s after the end
    assert outbox.flush(cfg, sys_) == []
    sys_.t = NOON + 5 * MIN
    assert outbox.flush(cfg, sys_) == [batch]


def test_a_brief_made_at_night_waits_for_the_morning(cfg, ntfy):
    """5: being made in quiet hours is not a reason to ring in them."""
    late = datetime(2026, 12, 11, 15, 30, tzinfo=UTC)  # 23:30 Taipei
    run(["brief", "--kind", "evening"], Sys(late), cfg)
    outbox.flush(cfg, Sys(late + 11 * MIN))
    assert ntfy.got == []


def test_quiet_hours_beginning_between_two_pushes_hold_the_second(cfg, ntfy, monkeypatch):
    late = datetime(2026, 12, 11, 14, 40, tzinfo=UTC)  # 22:40 Taipei
    for kind in ("evening", "weekly"):
        run(["brief", "--kind", kind], Sys(late), cfg)
    sys_ = Sys(late + 19 * MIN)

    def slow(*a):
        sys_.t += 2 * MIN  # 23:01 when the first one is done
        return ntfy.send(*a)

    monkeypatch.setattr(push, "SEND", slow)
    assert len(outbox.flush(cfg, sys_)) == 1 and len(ntfy.got) == 1


def test_a_reply_from_a_process_without_push_still_owes_the_push(cfg, ntfy):
    """6"""
    batch = _checkin(cfg, Sys())["batch"]
    cfg.ntfy_enabled = False
    run(["reply", batch], Sys(NOON + MIN), cfg)
    assert _state(cfg).told == {}
    cfg.ntfy_enabled = True
    assert outbox.flush(cfg, Sys(NOON + 2 * MIN)) == [batch]


def test_push_turned_off_for_good_ends_an_answered_batch_as_told(cfg, ntfy):
    batch = _checkin(cfg, Sys())["batch"]
    cfg.ntfy_enabled = False
    run(["reply", batch], Sys(NOON + MIN), cfg)
    assert _checkin(cfg, Sys(NOON + 120 * MIN))["fire"] is False
    assert _state(cfg).told and not _state(cfg).pending


def test_refusals_are_retried_less_and_less_often(cfg, ntfy, monkeypatch):
    """7: 429 or a wrong token is not hammered every two minutes."""
    tries = []
    monkeypatch.setattr(push, "SEND", lambda *a: tries.append(1) or 429)
    batch = _checkin(cfg, Sys())["batch"]
    run(["reply", batch], Sys(NOON), cfg)
    for k in range(1, 5 * 30):  # five hours, every 2 minutes
        outbox.flush(cfg, Sys(NOON + 2 * k * MIN))
    assert 6 <= len(tries) <= 10
    monkeypatch.setattr(push, "SEND", ntfy.send)
    assert outbox.flush(cfg, Sys(NOON + 361 * MIN)) == [batch]


@pytest.mark.parametrize(
    "bad",
    [
        7,
        {},
        {"at": "?", "fps": []},
        {"at": "2026-12-11T04:00:00", "fps": []},  # no time zone
        {"at": "2026-12-11T04:00:00+00:00", "fps": [], "title": "x"},
        {"at": "2026-12-11T04:00:00+00:00", "fps": [], "result_at": None},
        {"at": "2026-12-11T04:00:00+00:00", "fps": [[]]},
    ],
)
def test_one_broken_entry_does_not_hold_up_the_others(cfg, ntfy, bad):
    """8"""
    batch = _checkin(cfg, Sys())["batch"]
    path = outbox.state_path(cfg)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["pending"]["checkin-0-broken"] = data["sent"]["checkin-1-broken"] = bad
    path.write_text(json.dumps(data), encoding="utf-8")
    run(["reply", batch], Sys(NOON + MIN), cfg)
    _checkin(cfg, Sys(NOON + 30 * MIN))
    assert "ntfy 已接受" in run(["outbox"], Sys(), cfg)[1] and len(ntfy.got) == 1


def test_a_poll_answer_that_was_cut_short_is_not_a_no(cfg, server, monkeypatch):
    """9"""
    cfg.ntfy_server, got = server
    got += [{"sequence_id": "other"}, {"sequence_id": "b"}]
    assert push.has(cfg, "b", NOON) is True
    first_line = len(json.dumps(got[0])) + 1  # cut exactly between two messages
    monkeypatch.setattr(push, "MAX_POLL_BYTES", first_line)
    assert push.has(cfg, "b", NOON) is None


def test_a_real_reply_after_a_bare_ack_is_kept(cfg, ntfy, tmp_path):
    """10"""
    batch = _checkin(cfg, Sys())["batch"]
    run(["ack", batch], Sys(NOON + MIN), cfg)
    run(["reply", batch, "--file", _reply_file(tmp_path)], Sys(NOON + 2 * MIN), cfg)
    run(["ack", batch], Sys(NOON + 3 * MIN), cfg)
    assert "推薦今天回" in _state(cfg).sent[batch]["result"] and len(ntfy.got) == 1


def test_outbox_starts_with_what_rang_last(cfg, ntfy):
    """11"""
    first = _checkin(cfg, Sys())["batch"]
    second = run(["brief"], Sys(NOON + MIN), cfg)[1].split(" --file")[0].split()[-1]
    run(["reply", second], Sys(NOON + 2 * MIN), cfg)
    run(["reply", first], Sys(NOON + 3 * MIN), cfg)
    assert first in run(["outbox", "--last", "1"], Sys(), cfg)[1]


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


@pytest.mark.parametrize("kill_at", range(1, 12))
def test_killed_while_delivering_work(tmp_path, server, kill_at):
    # save "looking since", save notice, save "push begun", push, save "accepted"; 11 is
    # past the end. The
    # delivery itself is one SQLite transaction before all of these.
    url, got = server
    cfg = _cfg(tmp_path, url)
    tid = _verified(cfg)
    argv = ("work", "deliver", tid, "--where", "pr/7")
    assert _killed(cfg, tmp_path, NOON, kill_at, *argv) == (kill_at <= 10)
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


def _deliver_and_die(cfg, tid, now, monkeypatch):
    with monkeypatch.context() as mp:
        mp.setattr(outbox, "announce_work", lambda *a: None)
        _deliver(cfg, tid, now)


def test_a_brief_that_never_ran_does_not_count_as_told(calm, ntfy, monkeypatch):
    """Review 1: delivered 20:00, laptop asleep over the 21:00 brief, back 21:02."""
    eight = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
    _deliver_and_die(calm, _verified(calm, eight), eight, monkeypatch)
    outbox.tend(calm, Sys(eight + 62 * MIN))
    assert len(ntfy.got) == 1


def test_work_a_brief_showed_is_not_pushed_again(calm, ntfy, monkeypatch):
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    monkeypatch.setattr(outbox, "announce_work", lambda *a: None)
    out = run(["brief", "--kind", "evening"], Sys(NOON + MIN), calm)[1]
    monkeypatch.undo()
    monkeypatch.setattr(push, "SEND", ntfy.send)
    monkeypatch.setattr(push, "FETCH", ntfy.fetch)
    assert "做好了，等你確認" in out
    for k in range(20):
        outbox.tend(calm, Sys(NOON + (2 + 2 * k) * MIN))
    assert [m["title"] for m in ntfy.got] == ["祕書：晚間收尾"]


def test_work_the_brief_had_no_room_for_still_rings(calm, ntfy):
    """Review 2: a brief shows 15 rows per source."""
    tids = [_verified(calm) for _ in range(16)]
    ntfy.mode = "down"
    calm.max_interrupts_per_day = 1  # one is owed, the brief takes 15
    for tid in tids:
        _deliver(calm, tid)
    run(["brief"], Sys(NOON + MIN), calm)
    (listed,) = [i["lists"] for i in _state(calm).pending.values() if "lists" in i]
    assert len(listed) == 15
    ntfy.mode = "ok"
    calm.max_interrupts_per_day = 3
    outbox.tend(calm, Sys(NOON + 5 * MIN))
    (left,) = set(tids) - set(listed)
    assert [m["title"] for m in ntfy.got] == [f"祕書：{left} 做好了，等你確認"]


def test_work_delivered_at_night_waits_for_the_morning(calm, ntfy):
    night = datetime(2026, 12, 11, 17, 0, tzinfo=UTC)  # 01:00
    _deliver(calm, _verified(calm, night), night)
    outbox.tend(calm, Sys(night + 60 * MIN))
    assert ntfy.got == []
    outbox.tend(calm, Sys(night + 7 * 60 * MIN))  # 08:00
    assert len(ntfy.got) == 1


def test_work_accepted_while_the_push_waited_does_not_ring(calm, ntfy):
    """Review 3"""
    tid = _verified(calm)
    ntfy.mode = "refuse"
    _deliver(calm, tid)
    run(["work", "accept", tid, "--ref", "chat"], Sys(NOON + MIN), calm)
    ntfy.mode = "ok"
    outbox.tend(calm, Sys(NOON + 10 * MIN))
    assert ntfy.got == [] and not _state(calm).pending
    assert "不用推播了" in run(["outbox"], Sys(), calm)[1]


def test_a_brief_ends_a_work_push_that_kept_failing(calm, ntfy):
    """Review 4"""
    ntfy.mode = "refuse"
    _deliver(calm, _verified(calm))
    run(["brief"], Sys(NOON + MIN), calm)
    ntfy.mode = "ok"
    outbox.tend(calm, Sys(NOON + 20 * MIN))
    assert [m["title"] for m in ntfy.got] == ["祕書：晨報"]


def test_a_brief_during_the_push_does_not_lose_track_of_it(calm, ntfy, monkeypatch):
    def send(*a):
        monkeypatch.setattr(push, "SEND", ntfy.send)
        run(["brief"], Sys(NOON + MIN), calm)
        return ntfy.send(*a)

    tid = _verified(calm)
    monkeypatch.setattr(outbox, "flush", lambda *a: [])
    _deliver(calm, tid)
    monkeypatch.undo()
    monkeypatch.setattr(prep, "LOCK_WAIT_S", 0.05)
    monkeypatch.setattr(push, "FETCH", ntfy.fetch)
    monkeypatch.setattr(push, "SEND", send)
    outbox.tend(calm, Sys(NOON))
    (work,) = [i for i in _state(calm).sent.values() if i.get("work")]
    assert work["accepted_at"]


def test_old_deliveries_do_not_all_ring_after_the_update(calm, ntfy, monkeypatch):
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    outbox.tend(calm, Sys(NOON + 25 * 60 * MIN))
    assert ntfy.got == []


def test_one_odd_work_record_does_not_hold_up_the_rest(calm, ntfy, monkeypatch):
    """Review 7"""
    bad, good = _verified(calm), _verified(calm)
    _deliver_and_die(calm, bad, NOON, monkeypatch)
    _deliver_and_die(calm, good, NOON, monkeypatch)
    real = WorkStore.snapshot

    def snapshot(self):
        snap = real(self)
        snap.tasks[bad].history[-1]["at"] = "yesterday"
        return snap

    monkeypatch.setattr(WorkStore, "snapshot", snapshot)
    outbox.tend(calm, Sys(NOON + MIN))
    assert [good in m["title"] for m in ntfy.got] == [True]


def test_a_delivery_without_a_time_zone_is_refused(calm):
    from ai_workbench.secretary import work

    tid = _verified(calm)
    snap = WorkStore(calm.work_file).snapshot()
    run_id = snap.tasks[tid].evidence[-1]["run"]
    ev = {"op": "deliver", "id": tid, "where": "x", "run": run_id, "at": "2026-12-11T12:00:00"}
    work.apply(snap.tasks, ev)
    assert snap.tasks[tid].state == "verified" and "時區" in snap.tasks[tid].problems[0]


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


# --- found in the recheck of #110 -----------------------------------------------


def test_the_two_minutes_are_not_a_second_short(cfg, ntfy, monkeypatch):
    batch, sys_ = _checkin(cfg, Sys())["batch"], Sys(NOON + MIN)

    def breaks_off(*a):
        sys_.t += timedelta(seconds=10.9)
        raise TimeoutError

    monkeypatch.setattr(push, "SEND", breaks_off)
    run(["reply", batch], sys_, cfg)
    monkeypatch.setattr(push, "SEND", ntfy.send)
    ended = sys_.t
    sys_.t = ended + timedelta(seconds=119.5)
    assert outbox.flush(cfg, sys_) == []
    sys_.t = ended + timedelta(seconds=120)
    assert outbox.flush(cfg, sys_) == [batch]


def test_the_latest_reply_counts(cfg, ntfy, tmp_path):
    """A corrected reply replaces the text; it does not ring again."""
    batch = _checkin(cfg, Sys())["batch"]
    for text in ("先寫的", "改過的"):
        run(["reply", batch, "--file", _reply_file(tmp_path, text)], Sys(NOON + MIN), cfg)
    assert _state(cfg).sent[batch]["result"] == "改過的" and len(ntfy.got) == 1


def test_quiet_hours_beginning_while_ntfy_is_asked_hold_the_push(cfg, ntfy, monkeypatch):
    late = datetime(2026, 12, 11, 14, 50, tzinfo=UTC)  # 22:50 Taipei
    batch, sys_ = _checkin(cfg, Sys(late))["batch"], Sys(late + MIN)
    ntfy.mode = "down"
    run(["reply", batch], sys_, cfg)
    ntfy.mode = "ok"
    sys_.t = late + 9 * MIN  # 22:59

    def slow(*a):
        sys_.t += 2 * MIN
        return ntfy.fetch(*a)

    monkeypatch.setattr(push, "FETCH", slow)
    assert outbox.flush(cfg, sys_) == [] and ntfy.got == []
    sys_.t = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)  # 08:00
    assert outbox.flush(cfg, sys_) == [batch]


def test_the_push_thread_is_started_again_and_ends_with_the_watcher(cfg, ntfy, monkeypatch):
    from ai_workbench.secretary import cli

    class Stop(BaseException):
        pass

    stops, rounds = [], []

    def dies_once(system, cfg, stop):
        stops.append(stop)
        if len(stops) > 1:
            stop.wait(10)

    def next_round(_):
        rounds.append(1)
        for _ in range(200):  # the first thread is gone before round 2
            if len(rounds) > 1 or not any(t.name == "pushes" for t in threading.enumerate()):
                break
            threading.Event().wait(0.01)
        if len(rounds) == 3:
            assert not stops[-1].is_set()
            raise Stop

    monkeypatch.setattr(cli, "_look_after_pushes", dies_once)
    monkeypatch.setattr(cli.time, "sleep", next_round)
    with pytest.raises(Stop):
        run(["watch"], Sys(), cfg)
    assert len(stops) == 2 and stops[-1].is_set()  # started again once, then told to end


def test_the_wait_after_a_killed_attempt_is_not_a_second_short(cfg, ntfy, monkeypatch):
    """Nobody saw the attempt end: 30 s for it, then two minutes, from its exact start."""
    batch = _checkin(cfg, Sys())["batch"]
    began = NOON + MIN + timedelta(seconds=0.9)

    class Killed(BaseException):
        pass

    def dies(*a):
        raise Killed

    monkeypatch.setattr(push, "SEND", dies)
    with pytest.raises(Killed):
        run(["reply", batch], Sys(began), cfg)
    monkeypatch.setattr(push, "SEND", ntfy.send)
    assert outbox.flush(cfg, Sys(began + timedelta(seconds=149.5))) == []
    assert outbox.flush(cfg, Sys(began + timedelta(seconds=150))) == [batch]


@pytest.mark.parametrize("urgency, rings", [("CRITICAL", 1), ("URGENT", 0)])
def test_only_the_very_urgent_rings_at_night_on_the_normal_budget(cfg, ntfy, urgency, rings):
    """Stated in outbox.md: the critical budget is used up, and the push slips past 23:00."""
    cfg.max_critical_per_day = 0
    late = datetime(2026, 12, 11, 14, 58, tzinfo=UTC)  # 22:58 Taipei
    item = engine.Item("platform", "x", "Gateway 停了", engine.Urgency[urgency])

    def claim(sec):
        result = sec.checkin([item], late)
        title, prio = push.checkin_title(1, result["urgent"], result["critical"])
        sec.arm(result["batch"], title, prio, "")
        return result["batch"]

    batch = outbox._edit(cfg, claim)
    assert _state(cfg).pending[batch]["kind"] == "normal"
    outbox.flush(cfg, Sys(late + 12 * MIN))
    assert len(ntfy.got) == rings


# --- found in the recheck of #111 -----------------------------------------------


def test_work_counts_from_the_first_look_even_without_any_work(calm, ntfy, monkeypatch):
    """Delivered an hour after push was turned on; the laptop slept until the next day."""
    outbox.tend(calm, Sys())
    later = NOON + 60 * MIN
    _deliver_and_die(calm, _verified(calm, later), later, monkeypatch)
    outbox.tend(calm, Sys(NOON + 27 * 60 * MIN))
    assert len(ntfy.got) == 1


@pytest.mark.parametrize("by_brief", [False, True])
def test_work_waiting_weeks_for_a_yes_rings_once(calm, ntfy, monkeypatch, by_brief):
    tid = _verified(calm)
    if by_brief:
        _deliver_and_die(calm, tid, NOON, monkeypatch)
        with monkeypatch.context() as mp:
            mp.setattr(outbox, "announce_work", lambda *a: None)
            run(["brief"], Sys(NOON + MIN), calm)
            outbox.flush(calm, Sys(NOON + 12 * MIN))
    else:
        _deliver(calm, tid)
    assert len(ntfy.got) == 1
    for day in range(1, 40):
        _checkin(calm, Sys(NOON + day * 24 * 60 * MIN))  # drops what is over two weeks old
        outbox.tend(calm, Sys(NOON + day * 24 * 60 * MIN))
    assert not any(tid in batch for batch in _state(calm).sent)
    assert len(ntfy.got) == 1


def test_an_unreadable_work_record_holds_the_push(calm, ntfy, monkeypatch):
    """Not knowing whether the owner said yes is not a no."""
    tid = _verified(calm)
    ntfy.mode = "refuse"
    _deliver(calm, tid)
    ntfy.mode = "ok"

    def locked_out(self):
        raise sqlite3.OperationalError("database is locked")

    with monkeypatch.context() as mp:
        mp.setattr(WorkStore, "snapshot", locked_out)
        outbox.tend(calm, Sys(NOON + 10 * MIN))
        assert ntfy.got == [] and _state(calm).pending
    outbox.tend(calm, Sys(NOON + 12 * MIN))
    assert len(ntfy.got) == 1


def test_a_yes_while_ntfy_is_asked_stops_the_push(calm, ntfy, monkeypatch):
    tid = _verified(calm)
    ntfy.mode = "down"
    _deliver(calm, tid)
    ntfy.mode = "ok"

    def fetch(*a):
        run(["work", "accept", tid, "--ref", "chat"], Sys(NOON + 5 * MIN), calm)
        return ntfy.fetch(*a)

    monkeypatch.setattr(push, "FETCH", fetch)
    outbox.tend(calm, Sys(NOON + 5 * MIN))
    assert ntfy.got == [] and not _state(calm).pending


@pytest.mark.parametrize("announced", [False, True])
def test_work_only_a_replaced_brief_listed_still_rings(calm, ntfy, monkeypatch, announced):
    """The second brief replaces the first and has no room for (or cannot read) the work."""
    tid = _verified(calm)
    if announced:
        ntfy.mode = "refuse"
        _deliver(calm, tid)
        ntfy.mode = "ok"
    else:
        _deliver_and_die(calm, tid, NOON, monkeypatch)
    items = [engine.Item("work", tid, "做好了", engine.Urgency.INFO)]
    other = [engine.Item("commitment", "x", "別的事", engine.Urgency.NORMAL)]
    for at, shown in ((NOON + MIN, items), (NOON + 2 * MIN, other)):
        with monkeypatch.context() as mp:
            mp.setattr(cli_module, "collect", lambda *a, shown=shown: shown)
            mp.setattr(outbox, "tend", lambda *a: [])
            run(["brief"], Sys(at), calm)
    for k in range(10):
        outbox.tend(calm, Sys(NOON + (4 + 2 * k) * MIN))
    titles = [m["title"] for m in ntfy.got]
    assert titles == [f"祕書：{tid} 做好了，等你確認", "祕書：晨報"]
    assert _state(calm).fired["2026-12-11"]["normal"] == 1  # paid for once


def test_work_the_replacing_brief_lists_too_does_not_ring(calm, ntfy, monkeypatch):
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    with monkeypatch.context() as mp:
        mp.setattr(outbox, "tend", lambda *a: [])
        for k in (1, 2):
            run(["brief"], Sys(NOON + k * MIN), calm)
    for k in range(10):
        outbox.tend(calm, Sys(NOON + (4 + 2 * k) * MIN))
    assert [m["title"] for m in ntfy.got] == ["祕書：晨報"]


def test_a_brief_dropped_with_push_off_does_not_count_as_told(calm, ntfy, monkeypatch):
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    with monkeypatch.context() as mp:
        mp.setattr(outbox, "tend", lambda *a: [])
        run(["brief"], Sys(NOON + MIN), calm)
    calm.ntfy_enabled = False
    _checkin(calm, Sys(NOON + 200 * MIN))  # nobody replied: the brief is dropped
    calm.ntfy_enabled = True
    outbox.tend(calm, Sys(NOON + 202 * MIN))
    assert ["做好了" in m["title"] for m in ntfy.got] == [True]


# --- found in the last check of #111 --------------------------------------------


def test_work_refused_before_push_was_turned_off_rings_when_it_is_back(calm, ntfy):
    ntfy.mode = "refuse"
    _deliver(calm, _verified(calm))
    ntfy.mode, calm.ntfy_enabled = "ok", False
    _checkin(calm, Sys(NOON + 200 * MIN))  # past ack_timeout_min
    assert _state(calm).carried == {} and ntfy.got == []
    calm.ntfy_enabled = True
    outbox.tend(calm, Sys(NOON + 202 * MIN))
    outbox.tend(calm, Sys(NOON + 204 * MIN))
    assert len(ntfy.got) == 1


@pytest.mark.parametrize("announced", [False, True])
def test_a_brief_ntfy_keeps_refusing_does_not_hold_up_its_work(calm, ntfy, monkeypatch, announced):
    tid = _verified(calm)
    ntfy.mode = "refuse"
    if announced:
        _deliver(calm, tid)
    else:
        _deliver_and_die(calm, tid, NOON, monkeypatch)
    with monkeypatch.context() as mp:
        mp.setattr(outbox, "tend", lambda *a: [])
        run(["brief"], Sys(NOON + MIN), calm)
    ntfy.mode = "ok"

    def send(url, data, *rest):
        return 400 if "晨報" in json.loads(data)["title"] else ntfy.send(url, data, *rest)

    monkeypatch.setattr(push, "SEND", send)
    for k in range(30):
        outbox.tend(calm, Sys(NOON + (3 + 2 * k) * MIN))
    assert [m["title"] for m in ntfy.got] == [f"祕書：{tid} 做好了，等你確認"]


# --- follow-ups (#58) --------------------------------------------------------------


class Stop(BaseException):
    """What ends the watcher, like Ctrl+C."""


def _stop_during_a_push(cfg, ntfy, monkeypatch, finish, finish_after_s=None):
    """Two pushes are owed; the watcher is told to end while the first is on its way."""
    for tid in (_verified(cfg), _verified(cfg)):
        _deliver_and_die(cfg, tid, NOON, monkeypatch)
    sending = threading.Event()

    def send(*a):
        sending.set()
        assert finish.wait(30)
        return ntfy.send(*a)

    def end_it(_):
        assert sending.wait(10)
        if finish_after_s is not None:
            threading.Timer(finish_after_s, finish.set).start()
        raise Stop

    monkeypatch.setattr(push, "SEND", send)
    monkeypatch.setattr(cli_module, "backup", None)  # its error is caught; keeps this short
    # cli's own sleep only: waiting for a file lock sleeps too, in the push thread as well.
    clock = SimpleNamespace(sleep=end_it, monotonic=time.monotonic)
    monkeypatch.setattr(cli_module, "time", clock)
    # Only the push thread pushes here.
    real = outbox.tend

    def tend(*a, **k):
        return real(*a, **k) if threading.current_thread().name == "pushes" else []

    monkeypatch.setattr(outbox, "tend", tend)
    with pytest.raises(Stop):
        run(["watch"], Sys(), cfg)


def test_the_watcher_waits_for_a_push_on_its_way_and_begins_no_other(calm, ntfy, monkeypatch):
    _stop_during_a_push(calm, ntfy, monkeypatch, threading.Event(), finish_after_s=0.3)
    state = _state(calm)  # read right after the watcher ended
    assert len(ntfy.got) == 1 and len(state.sent) == 1
    (left,) = state.pending.values()
    assert "push_at" not in left  # not begun, so the next watcher just sends it


def test_a_stuck_push_does_not_keep_the_watcher_alive(calm, ntfy, monkeypatch):
    monkeypatch.setattr(cli_module, "STOP_WAIT_S", 0.2)
    began, finish = time.monotonic(), threading.Event()
    try:
        _stop_during_a_push(calm, ntfy, monkeypatch, finish)
        assert time.monotonic() - began < 10  # the push itself would hang for 30 s
        assert ntfy.got == [] and len(_state(calm).pending) == 2
    finally:
        finish.set()
        for t in threading.enumerate():
            if t.name == "pushes":
                t.join(10)


@pytest.mark.parametrize("bad", [None, [], ["W1211-1"], "W1211-1", 3, {"W1211-1": None}])
def test_an_unreadable_carried_list_does_not_stop_pushes(calm, ntfy, bad):
    tid = _verified(calm)
    path = outbox.state_path(calm)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"carried": bad}), encoding="utf-8")
    _deliver(calm, tid)
    _watch(calm, NOON + 2 * MIN)
    assert len(ntfy.got) == 1 and list(_state(calm).carried) == [tid]


@pytest.mark.parametrize("bad", [None, 3, "soon", "2026-12-10T12:00:00"])
def test_an_unreadable_start_time_does_not_silence_finished_work(calm, ntfy, bad):
    tid = _verified(calm)
    path = outbox.state_path(calm)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"work_since": bad}), encoding="utf-8")
    _deliver(calm, tid)
    _watch(calm, NOON + 2 * MIN)
    assert len(ntfy.got) == 1


def test_a_broken_carried_entry_leaves_the_others_as_they_are(calm, ntfy, monkeypatch):
    told, unclear = _verified(calm), _verified(calm)
    path = outbox.state_path(calm)
    path.parent.mkdir(parents=True, exist_ok=True)
    carried = {told: NOON.isoformat(), unclear: None}
    path.write_text(json.dumps({"carried": carried}), encoding="utf-8")
    for tid in (told, unclear):
        _deliver(calm, tid)
    _watch(calm, NOON + 2 * MIN)
    assert [m["title"] for m in ntfy.got] == [f"祕書：{unclear} 做好了，等你確認"]
    after = _state(calm).carried
    assert after[told] == carried[told] and set(after) == {told, unclear}


def test_work_waits_its_turn_even_when_more_is_delivered_every_day(calm, ntfy, monkeypatch):
    """One push a day, two waiting, one more each day: nobody is passed over."""
    calm.max_interrupts_per_day = 1
    day = 24 * 60 * MIN
    second, first = _verified(calm), _verified(calm)  # delivery counts, not the id
    _deliver_and_die(calm, first, NOON, monkeypatch)
    _deliver_and_die(calm, second, NOON + MIN, monkeypatch)
    order = [first, second]
    for k in range(4):
        if k:
            order.append(_verified(calm, NOON + k * day))
            _deliver_and_die(calm, order[-1], NOON + k * day, monkeypatch)
        outbox.tend(calm, Sys(NOON + k * day + 2 * MIN))
    assert [m["title"] for m in ntfy.got] == [f"祕書：{t} 做好了，等你確認" for t in order[:4]]


@pytest.mark.parametrize("edge", ["quiet hours end", "midnight"])
@pytest.mark.parametrize("calls_before", range(5))
def test_one_look_uses_one_time_for_all_work(calm, ntfy, monkeypatch, edge, calls_before):
    """The clock passes the edge between two pieces of work: the later one must not get
    the only push of the day because the first was looked at a moment too early."""
    calm.max_interrupts_per_day = 1
    if edge == "midnight":  # today's push is used, tomorrow's is not
        calm.quiet_start = calm.quiet_end = "00:00"
        _deliver(calm, _verified(calm))
        at = datetime(2026, 12, 11, 16, 0, tzinfo=UTC)
    else:
        at = datetime(2026, 12, 12, 0, 0, tzinfo=UTC)  # 08:00 Taipei
    first, second = _verified(calm), _verified(calm)
    _deliver_and_die(calm, first, NOON + MIN, monkeypatch)
    _deliver_and_die(calm, second, NOON + 2 * MIN, monkeypatch)

    class Ticking(Sys):
        def now(self):
            self.t += timedelta(seconds=1)
            return self.t

    outbox._edit(calm, lambda sec: sec.watch_work(NOON))  # not the first look
    outbox.announce_work(calm, Ticking(at - timedelta(seconds=calls_before + 1)))
    outbox.announce_work(calm, Sys(at + MIN))
    assert [i["work"] for i in _state(calm).pending.values()] == [first]


def test_told_to_end_while_waiting_for_the_lock_no_push_begins(calm, ntfy, monkeypatch):
    ntfy.mode = "refuse"
    _deliver(calm, _verified(calm))
    ntfy.mode, stop, asked = "ok", threading.Event(), []
    real_get, real_locked = WorkStore.get, outbox.locked

    def get(self, tid):  # the last thing looked up before the push begins
        asked.append(tid)
        return real_get(self, tid)

    @contextlib.contextmanager
    def locked(path, *a):
        with real_locked(path, *a):
            if asked:
                stop.set()
            yield

    monkeypatch.setattr(WorkStore, "get", get)
    monkeypatch.setattr(outbox, "locked", locked)
    assert outbox.flush(calm, Sys(NOON + 5 * MIN), stop.is_set) == []
    assert stop.is_set() and ntfy.got == []
    (left,) = _state(calm).pending.values()
    assert "push_at" not in left


def test_after_a_damaged_start_time_older_work_still_rings(calm, ntfy, monkeypatch):
    """Delivered two days ago and never told: "from now on" would leave it out for good."""
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    path = outbox.state_path(calm)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"work_since": "soon"}), encoding="utf-8")
    _watch(calm, NOON + 2 * 24 * 60 * MIN)
    assert len(ntfy.got) == 1


def test_told_to_end_while_asking_ntfy_no_push_begins(calm, ntfy, monkeypatch):
    ntfy.mode = "down"  # an attempt without an answer: the next look asks ntfy first
    _deliver(calm, _verified(calm))
    ntfy.mode = "ok"
    before, stop = _state(calm).pending, threading.Event()

    def fetch(*a):
        stop.set()
        return ntfy.fetch(*a)

    monkeypatch.setattr(push, "FETCH", fetch)
    later = Sys(NOON + 5 * MIN)
    assert outbox.flush(calm, later, stop.is_set) == []
    assert stop.is_set() and ntfy.got == [] and _state(calm).pending == before
    assert len(outbox.flush(calm, later)) == 1  # the next watcher sends it


def _slow_record(monkeypatch, sys_, until):
    """After the work record is read, waiting for the state's lock ends at ``until``."""
    real_snapshot, real_locked, read = WorkStore.snapshot, outbox.locked, []

    def snapshot(self):
        read.append(1)
        return real_snapshot(self)

    @contextlib.contextmanager
    def locked(path, *a):
        with real_locked(path, *a):
            if read:
                sys_.t = until
            yield

    monkeypatch.setattr(WorkStore, "snapshot", snapshot)
    monkeypatch.setattr(outbox, "locked", locked)


def test_work_announced_after_midnight_is_paid_for_by_the_new_day(calm, ntfy, monkeypatch):
    calm.quiet_start = calm.quiet_end = "00:00"  # no quiet hours
    calm.max_interrupts_per_day = 1
    noon = _verified(calm)
    _deliver(calm, noon)  # today's one is used
    late = datetime(2026, 12, 11, 15, 59, 59, tzinfo=UTC)  # 23:59:59 Taipei
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    sys_ = Sys(late)
    _slow_record(monkeypatch, sys_, late + timedelta(seconds=2))
    outbox.announce_work(calm, sys_)
    assert _state(calm).fired == {"2026-12-11": {"normal": 1}, "2026-12-12": {"normal": 1}}


def test_work_is_not_announced_when_quiet_hours_began_meanwhile(calm, ntfy, monkeypatch):
    before = datetime(2026, 12, 11, 14, 59, 59, tzinfo=UTC)  # 22:59:59 Taipei
    calm.quiet_start = "23:00"
    _deliver_and_die(calm, _verified(calm), NOON, monkeypatch)
    sys_ = Sys(before)
    _slow_record(monkeypatch, sys_, before + timedelta(seconds=2))
    outbox.announce_work(calm, sys_)
    assert _state(calm).pending == {} and _state(calm).fired == {}
