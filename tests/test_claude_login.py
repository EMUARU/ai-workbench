import json
import sys
import threading
import time

import pytest

from ai_workbench.secretary import claude_login
from ai_workbench.secretary.config import SecretaryConfig, load_config

# Stands in for `claude`: checks the request, "renews" after a delay, and records in
# `early` if its input was closed before the new sign-in was saved.
FAKE = """
import json, pathlib, sys, threading, time
creds, early, mode = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3]
assert json.loads(sys.stdin.readline())["request"]["subtype"] == "initialize"
saved = []
def watch():
    sys.stdin.read()
    if not saved:
        early.write_text("early")
        time.sleep(0.7)
t = threading.Thread(target=watch); t.start()
if mode == "renew":
    text = creds.read_text()
    creds.write_text(text[:20])  # caught mid-write
    time.sleep(1.5)
    d = json.loads(text); d["claudeAiOauth"]["expiresAt"] += 28800000
    creds.write_text(json.dumps(d)); saved.append(1); time.sleep(0.3)
elif mode == "blank":
    d = json.loads(creds.read_text())
    d["claudeAiOauth"].update(accessToken="", refreshToken="", expiresAt=0)
    creds.write_text(json.dumps(d)); saved.append(1); time.sleep(0.3)
t.join()
"""


def _creds(path, expires_s, token="TOKEN-SECRET"):
    oauth = {"accessToken": token, "refreshToken": token, "expiresAt": int(expires_s * 1000)}
    path.write_text(json.dumps({"claudeAiOauth": oauth}), encoding="utf-8")


@pytest.fixture
def fake(tmp_path, monkeypatch):
    def setup(mode):
        creds, early, script = tmp_path / "c.json", tmp_path / "early", tmp_path / "fake.py"
        script.write_text(FAKE, encoding="utf-8")
        _creds(creds, time.time() + 60)
        monkeypatch.setattr(claude_login, "_ARGS", [str(script), str(creds), str(early), mode])
        return creds, early

    return setup


def _loop(path, log, renewer, seconds=0.2):
    stop = threading.Event()
    t = threading.Thread(
        target=claude_login.keep_fresh, args=(log, path, renewer, stop, 0.01), daemon=True
    )
    t.start()
    time.sleep(seconds)
    alive = t.is_alive()
    stop.set()
    t.join(5)
    return alive


def test_input_stays_open_until_the_new_sign_in_is_saved(fake):
    creds, early = fake("renew")
    assert claude_login.renew(creds, sys.executable, timeout_s=20) == "已換新"
    assert not early.exists()


def test_blanked_sign_in_is_reported_as_signed_out(fake):
    creds, _ = fake("blank")
    assert "重新登入" in claude_login.renew(creds, sys.executable, timeout_s=2)


def test_unchanged_sign_in_is_not_called_success(fake):
    creds, _ = fake("nothing")
    assert claude_login.renew(creds, sys.executable, timeout_s=1) == "還沒換新，稍後再試"


def test_nothing_is_started_when_signed_out(tmp_path):
    assert "沒有啟動" in claude_login.renew(tmp_path / "none.json", "no-such-program")


def test_a_monitoring_error_still_waits_for_the_process(fake, tmp_path, monkeypatch):
    creds, early = fake("nothing")
    real, calls = claude_login.read_expiry, []

    def flaky(path):
        calls.append(path)
        if len(calls) == 3:
            raise RuntimeError
        return real(path)

    started, popen = [], claude_login.subprocess.Popen

    def spy(*args, **kw):
        started.append(popen(*args, **kw))
        return started[-1]

    monkeypatch.setattr(claude_login, "read_expiry", flaky)
    monkeypatch.setattr(claude_login.subprocess, "Popen", spy)
    with pytest.raises(RuntimeError):
        claude_login.renew(creds, sys.executable, timeout_s=20)
    assert early.exists()
    assert started[0].returncode is not None  # exited, not just told to


def test_a_partial_read_after_exit_is_still_a_success(fake, monkeypatch):
    creds, _ = fake("renew")
    good, seq = time.time() + 28800, iter([time.time() + 60, 0.0, claude_login.UNREADABLE])
    monkeypatch.setattr(claude_login, "read_expiry", lambda p: next(seq, good))
    assert claude_login.renew(creds, sys.executable, timeout_s=0) == "已換新"
    assert next(seq, None) is None  # the unreadable sample came after the process had exited


@pytest.mark.parametrize("text", ["{", "[]", '{"claudeAiOauth": "x"}', '{"claudeAiOauth": {}}'])
def test_odd_files_never_count_as_signed_in(tmp_path, text):
    f = tmp_path / "c.json"
    f.write_text(text, encoding="utf-8")
    assert claude_login.read_expiry(f) in (claude_login.SIGNED_OUT, claude_login.UNREADABLE)


def test_renews_near_expiry_then_backs_off(tmp_path):
    f, log, calls = tmp_path / "c.json", tmp_path / "s" / "log", []
    _creds(f, time.time() + 60)

    def failing(path):
        calls.append(path)
        raise RuntimeError("TOKEN-SECRET")

    assert _loop(f, log, failing)
    assert len(calls) == 1
    text = log.read_text(encoding="utf-8")
    assert "RuntimeError" in text and "SECRET" not in text


def test_usage_refresh_waits_for_a_renewal(tmp_path):
    f, order = tmp_path / "c.json", []
    _creds(f, time.time() + 60)
    begun = threading.Event()

    def slow(path):
        begun.set()
        time.sleep(0.3)
        order.append("renewed")
        return "已換新"

    stop = threading.Event()
    args = (tmp_path / "log", f, slow, stop, 0.01)
    threading.Thread(target=claude_login.keep_fresh, args=args, daemon=True).start()
    assert begun.wait(5)
    with claude_login.not_renewing(path=f):
        order.append("status")
    stop.set()
    assert order == ["renewed", "status"]


def test_usage_refresh_cannot_overtake_a_due_renewal(tmp_path):
    f, order = tmp_path / "c.json", []
    _creds(f, time.time() - 60)  # already expired, and the refresh gets there first

    def renewer(path):
        order.append("renewed")
        _creds(f, time.time() + 28800)
        return "已換新"

    args = (tmp_path / "log", f, renewer, threading.Event(), 60)
    threading.Timer(0.7, claude_login.keep_fresh, args).start()
    with claude_login.not_renewing(path=f, head_start_s=20):
        order.append("status")
    args[3].set()
    assert order == ["renewed", "status"]


def test_a_stuck_renewal_does_not_stop_the_watcher(tmp_path):
    with claude_login.BUSY, claude_login.not_renewing(0.01, tmp_path / "none"):
        pass
    assert not claude_login.BUSY.locked()


def test_fresh_or_signed_out_is_left_alone(tmp_path):
    f, calls = tmp_path / "c.json", []
    _creds(f, time.time() + 7200)
    _loop(f, tmp_path / "log", calls.append)
    _creds(f, time.time() + 60, token="")
    _loop(f, tmp_path / "log", calls.append)
    assert calls == []


def test_deeply_nested_json_is_only_unreadable(tmp_path, monkeypatch):
    def too_deep(text):
        raise RecursionError

    _creds(tmp_path / "c.json", 1)
    monkeypatch.setattr(claude_login.json, "loads", too_deep)
    assert claude_login.read_expiry(tmp_path / "c.json") == claude_login.UNREADABLE


def test_relative_config_dir_is_made_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "cfg")
    assert claude_login.credentials_path() == tmp_path.resolve() / "cfg" / ".credentials.json"


def test_huge_expiry_is_not_an_error(tmp_path):
    f = tmp_path / "c.json"
    _creds(f, 1)
    f.write_text(f.read_text(encoding="utf-8").replace("1000", "9" * 400), encoding="utf-8")
    assert claude_login.read_expiry(f) == claude_login.SIGNED_OUT


def test_loop_survives_an_unwritable_log_and_stderr(tmp_path, monkeypatch):
    class Closed:
        def write(self, text):
            raise OSError

    monkeypatch.setattr(sys, "stderr", Closed())
    f = tmp_path / "c.json"
    _creds(f, time.time() + 60)
    assert _loop(f, tmp_path, lambda p: "已換新")  # the log path is a directory


def test_config_switch(tmp_path):
    f = tmp_path / "s.toml"
    f.write_text("[quota]\nclaude_login_renew = true\n", encoding="utf-8")
    assert load_config(f).claude_login_renew is True
    assert SecretaryConfig().claude_login_renew is False
