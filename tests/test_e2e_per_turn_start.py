"""The end-to-end script waits long enough for a slow Gateway, and not for a dead one (#88)."""

from __future__ import annotations

import importlib.util
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "e2e_per_turn.py"
_spec = importlib.util.spec_from_file_location("e2e_per_turn", SCRIPT)
e2e = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(e2e)


@pytest.fixture
def lab(tmp_path):
    """A stand-in for OpenClaw: ``fake(code)`` is what ``gateway run`` does."""
    script = tmp_path / "fake.py"
    made = e2e.Lab(sys.executable, str(script), tmp_path)
    made.fake = lambda code: script.write_text(code, encoding="utf-8")
    yield made
    if made.gateway:
        made.gateway.kill()
        made.gateway.wait()


def test_a_gateway_that_gets_ready_in_time_is_used(lab):
    lab.fake("import time; time.sleep(0.5); print('[gateway] ready', flush=True); time.sleep(60)")
    lab.start(30)
    assert lab.gateway.poll() is None


def test_the_wait_is_the_one_asked_for(lab):
    lab.fake("import time; time.sleep(60)")
    with pytest.raises(RuntimeError, match="not ready in 0.2 s"):
        lab.start(0.2)


def test_a_gateway_that_died_is_reported_at_once(lab):
    lab.fake("raise SystemExit('bad config')")
    began = time.monotonic()
    with pytest.raises(RuntimeError, match="stopped: .*bad config"):
        lab.start(60)
    assert time.monotonic() - began < 30


def test_ready_and_then_gone_is_not_ready(lab):
    lab.fake("print('[gateway] ready', flush=True)")
    with pytest.raises(RuntimeError, match="stopped"):
        lab.start(30)


@pytest.mark.parametrize("text", ["0", "-5", "nan", "inf", "soon"])
def test_a_wait_that_makes_no_sense_is_refused(text, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["e2e", "--openclaw", "x", f"--start-wait={text}"])
    with pytest.raises(SystemExit):
        e2e.main()
    assert "--start-wait" in capsys.readouterr().err
