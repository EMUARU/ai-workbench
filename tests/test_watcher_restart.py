"""The secretary's watcher comes back when it dies on its own (#58)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
from datetime import timedelta
from pathlib import Path

import pytest

from ai_workbench.doctor import checks, playbook
from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.engine import Doctor
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.state import DoctorState, load_state, save_state
from ai_workbench.doctor.system import CmdResult, RealSystem, kill_tree
from ai_workbench.secretary import watcher
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig, load_config


class Quiet:
    gateway_up = False

    def __init__(self):
        self.said = []

    def notify(self, title, body):
        self.said.append(body)


class Laptop(RealSystem):
    """Really starts processes, but remembers them so the test can end them."""

    def __init__(self):
        self.procs, self.skew = [], timedelta(0)

    def now(self):
        return super().now() + self.skew

    def launch(self, cmd):
        self.procs.append(subprocess.Popen(cmd))  # noqa: S603 - our own interpreter
        return CmdResult(0)


@pytest.fixture
def laptop():
    system = Laptop()
    yield system
    for p in system.procs:
        kill_tree(p)


@pytest.fixture
def cfg(tmp_path):
    q = tmp_path.as_posix()
    toml = tmp_path / "secretary.toml"
    toml.write_text(
        f'[paths]\nopenclaw = "no-such-openclaw"\nstate_dir = "{q}/s"\n'
        f'commitments_file = "{q}/c.jsonl"\ndecisions_file = "{q}/d.jsonl"\n'
        f'work_file = "{q}/w.sqlite3"\nquota_ledger = "{q}/q.csv"\n'
        "[github]\ngithub_enabled = false\n"
        "[quota]\nusage_refresh_min = 0\n",  # a real watcher must not call vendors' programs
        encoding="utf-8",
    )
    return DoctorConfig(
        state_dir=str(tmp_path / "doctor"),
        incident_dir=str(tmp_path / "inc"),
        secretary_config=str(toml),
    )


def _doctor(cfg, system, state=None):
    return Doctor(system, cfg, state or DoctorState(), Quiet(), [checks.check_secretary])


def _until_gone(cfg):
    """The system frees the lock a moment after the process ends."""
    sec, end = load_config(cfg.secretary_config), time.monotonic() + 20
    while watcher.alive(sec):
        assert time.monotonic() < end, "the watcher did not end"
        time.sleep(0.1)


def test_a_killed_watcher_is_started_again(cfg, laptop, monkeypatch):
    monkeypatch.setattr(playbook, "SECRETARY_SETTLE_S", 0.5)
    doctor = _doctor(cfg, laptop)
    assert doctor.run_once().incidents[0].outcome == "recovered"  # none was running
    assert doctor.run_once().incidents == [] and len(laptop.procs) == 1  # alive: left alone

    # No cleanup of its own. The tree: on Windows the venv's python is only a launcher.
    kill_tree(laptop.procs[0])
    _until_gone(cfg)
    report = doctor.run_once()
    assert report.incidents[0].symptom == "secretary_down"
    assert report.incidents[0].outcome == "recovered"
    assert len(laptop.procs) == 2 and laptop.procs[1].poll() is None
    assert doctor.notifier.said == []  # repaired without bothering the owner


def test_a_second_watcher_does_not_run_next_to_the_first(cfg, monkeypatch):
    monkeypatch.setattr(watcher, "START_WAIT_S", 0.1)
    sec = load_config(cfg.secretary_config)
    with watcher.running(sec):
        code, out = run(["watch"], RealSystem(), sec)
    assert code == 0 and "已經有一個" in out


def test_a_watcher_that_keeps_dying_ends_with_the_owner_not_in_a_loop(cfg, tmp_path):
    class Dies(Laptop):
        def launch(self, cmd):
            self.procs.append(cmd)
            return CmdResult(0)

        def sleep(self, s):
            self.skew += timedelta(seconds=s)

        def monotonic(self):
            return self.skew.total_seconds()

    system, path = Dies(), tmp_path / "state.json"
    said = []
    for _ in range(12):  # one hour of rounds, with doctor's memory saved in between
        doctor = _doctor(cfg, system, load_state(path))
        doctor.run_once()
        said += doctor.notifier.said
        save_state(path, doctor.state)
        system.skew += timedelta(minutes=4)
    assert len(system.procs) == playbook.SECRETARY_STARTS_PER_HOUR
    assert len(said) == 1 and "祕書背景程序起不來" in said[0]
    system.skew += timedelta(hours=1)
    _doctor(cfg, system, load_state(path)).run_once()
    assert len(system.procs) == playbook.SECRETARY_STARTS_PER_HOUR + 1  # tries again later


def test_a_start_counts_even_if_doctor_dies_while_waiting(cfg):
    """Review 3"""

    class Dead(BaseException):
        pass

    class Laptop2(Laptop):
        def launch(self, cmd):
            raise Dead

    path = Path(cfg.state_dir) / "state.json"
    for _ in range(3):
        with pytest.raises(Dead):
            _doctor(cfg, Laptop2(), load_state(path)).run_once()
    assert len(load_state(path).secretary_starts) == 3
    _doctor(cfg, Laptop2(), load_state(path)).run_once()  # the fourth is not tried


def test_a_watcher_that_stops_right_after_starting_is_not_a_repair(cfg, laptop, monkeypatch):
    """Review 5"""
    looks = iter([Status.FAIL, Status.OK, Status.FAIL])
    down = checks.CheckResult("secretary", Status.FAIL, "secretary_down", "x")
    up = checks.CheckResult("secretary", Status.OK)

    def look(*a):
        return up if next(looks) is Status.OK else down

    monkeypatch.setattr(playbook, "check_secretary", look)
    monkeypatch.setattr(playbook, "SECRETARY_SETTLE_S", 0)
    monkeypatch.setattr(laptop, "launch", lambda cmd: CmdResult(0))
    doctor = _doctor(cfg, laptop)
    assert doctor.run_once().incidents[0].outcome == "escalated"


def test_looks_at_the_same_time_do_not_take_each_other_for_a_watcher(cfg):
    """Review 4"""
    sec, seen = load_config(cfg.secretary_config), []
    looks = [
        threading.Thread(target=lambda: seen.extend(watcher.alive(sec) for _ in range(20)))
        for _ in range(4)
    ]
    [t.start() for t in looks]
    [t.join() for t in looks]
    assert len(seen) == 80 and not any(seen)


def test_an_unreadable_secretary_config_is_named_not_started(cfg, laptop):
    Path(cfg.secretary_config).write_text("[paths]\nnope = 1\n", encoding="utf-8")
    doctor = _doctor(cfg, laptop)
    assert doctor.run_once().incidents[0].outcome == "escalated"
    assert laptop.procs == [] and len(doctor.notifier.said) == 1


def test_off_unless_configured():
    assert checks.check_secretary not in checks.enabled_checks(DoctorConfig())
    on = checks.enabled_checks(DoctorConfig(secretary_config="x.toml"))
    assert checks.check_secretary in on


def test_the_lock_does_not_outlive_the_watcher_through_its_children(tmp_path):
    """A command the watcher started may still run after it dies; that is not a watcher."""
    code = (
        "import subprocess, sys, os\n"
        "from ai_workbench.secretary import watcher\n"
        "from ai_workbench.secretary.config import SecretaryConfig\n"
        "with watcher.running(SecretaryConfig(state_dir=sys.argv[1])):\n"
        "    p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'],\n"
        "        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n"
        "    print(p.pid, flush=True)\n"
        "    os._exit(9)\n"
    )
    out = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, timeout=30
    )
    assert out.returncode == 9, out.stderr
    up = watcher.alive(SecretaryConfig(state_dir=str(tmp_path)))
    # Also proves the child was still there: ending a process that is gone raises.
    os.kill(int(out.stdout), 15)
    assert not up


def test_a_look_does_not_stop_a_watcher_from_starting(cfg):
    sec = load_config(cfg.secretary_config)
    assert not watcher.alive(sec)
    with watcher.running(sec):
        assert watcher.alive(sec)
        assert checks.check_secretary(RealSystem(), cfg, None).status is Status.OK
    assert not watcher.alive(sec)
