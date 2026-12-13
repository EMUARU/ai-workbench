import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_workbench.doctor import checks
from ai_workbench.doctor.config import DoctorConfig, load_config
from ai_workbench.doctor.engine import Doctor
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.notify import Notifier, one_line, openclaw_event_command, toast_command
from ai_workbench.doctor.state import DoctorState, load_state, save_state
from ai_workbench.doctor.system import CmdResult, HttpResult

T0 = datetime(2026, 12, 11, 2, 0, tzinfo=UTC)


class FakeSystem:
    """A scripted laptop. ``gateway`` is one of: ok, slow, down, wedged, booting, not_ready."""

    def __init__(self):
        self.t = 0.0
        self.gateway = "ok"
        self.boot_left = 0.0  # seconds a restart takes before /readyz turns 200
        self.gateway_after_restart = "ok"
        self.restart_rc = 0
        self.stop_rc = 0
        self.supervisors = 0
        self.launched: list[list[str]] = []
        self.tailscale = {"BackendState": "Running"}
        self.serve = '{"TCP": {"443": {}}}'
        self.models = {"auth": {"oauth": {"profiles": [{"provider": "openai", "status": "ok"}]}}}
        self.gh_rc = 0
        self.gh_installed = True
        self.winget_rc = 0
        self.disk = {"C:\\": 100.0, "D:\\": 100.0}
        self.cleaned = 0
        self.calls: list[list[str]] = []

    # --- time
    def now(self):
        return T0 + timedelta(seconds=self.t)

    def monotonic(self):
        return self.t

    def sleep(self, s):
        self.t += s
        if self.boot_left > 0:
            self.boot_left -= s
            if self.boot_left <= 0:
                self.gateway = self.gateway_after_restart

    # --- http
    def http_get(self, url, timeout_s):
        g = self.gateway
        if g == "down":
            return HttpResult(None, 0.01, "refused")
        if g == "wedged":
            self.t += timeout_s
            return HttpResult(None, timeout_s, "timed out")
        if url.endswith("/healthz"):
            return HttpResult(200, 8.0 if g == "slow" else 0.05)
        if g in ("booting", "not_ready"):
            return HttpResult(503, 0.05)
        return HttpResult(200, 8.0 if g == "slow" else 0.05)

    # --- commands
    def run(self, cmd, timeout_s):
        self.calls.append(cmd)
        joined = " ".join(cmd)
        if "--task-supervisor" in joined:
            return CmdResult(0, f"{self.supervisors}\n")
        if "gateway stop" in joined:
            if self.stop_rc == 0:
                self.supervisors = 0
                self.gateway = "down"
            return CmdResult(self.stop_rc)
        if "gateway restart" in joined or "gateway start" in joined:
            if self.restart_rc == 0:
                self.gateway = "booting"
                self.boot_left = 60
            return CmdResult(self.restart_rc, err="" if self.restart_rc == 0 else "boom")
        if "doctor --fix" in joined:
            return CmdResult(0, "fixed")
        if "serve status" in joined:
            return CmdResult(0, self.serve)
        if cmd[1:3] == ["status", "--json"]:
            return CmdResult(0, json.dumps(self.tailscale))
        if cmd[1:] == ["up"]:
            self.tailscale = {"BackendState": "Running"}
            return CmdResult(0)
        if "models status" in joined:
            if self.models == "timeout":
                return CmdResult(-2, err="timed out")
            if self.models == "missing":
                return CmdResult(-1, err="not found")
            out = self.models if isinstance(self.models, str) else json.dumps(self.models)
            return CmdResult(0, out)
        if cmd[1:] == ["auth", "status"]:
            if not self.gh_installed:
                return CmdResult(-1, err="not found")
            return CmdResult(self.gh_rc)
        if cmd[1:3] == ["install", "--id"]:
            if self.winget_rc == 0:
                self.gh_installed = True
            return CmdResult(self.winget_rc)
        return CmdResult(0)

    def launch(self, cmd):
        self.launched.append(cmd)
        self.supervisors += 1
        self.gateway = "booting"
        self.boot_left = 60
        return CmdResult(0)

    def disk_free_gb(self, path):
        return self.disk.get(path)

    def clean_old_files(self, directory, min_age_days):
        self.cleaned += 1
        self.disk = {k: 50.0 for k in self.disk}
        return 7

    def called(self, needle):
        return [c for c in self.calls if needle in " ".join(c)]


@pytest.fixture
def cfg(tmp_path):
    return DoctorConfig(
        state_dir=str(tmp_path / "state"),
        incident_dir=str(tmp_path / "data" / "incidents"),
        notify_toast=True,
        cleanup_dirs=[str(tmp_path / "tmp")],
    )


def make(cfg, sys=None, state=None):
    sys = sys or FakeSystem()
    state = state or DoctorState()
    return sys, state, Doctor(sys, cfg, state, Notifier(sys, cfg))


def incidents(cfg):
    out = []
    for f in sorted((__import__("pathlib").Path(cfg.incident_dir)).glob("*.jsonl")):
        out += [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
    return out


def notified(sys):
    return sys.called("system event")


# ---------------------------------------------------------------- checks


def test_all_healthy_logs_nothing(cfg):
    sys, _, doc = make(cfg)
    report = doc.run_once()
    assert report.all_healthy
    assert [r.status for r in report.results] == [Status.OK] * 5
    assert incidents(cfg) == []


def test_gateway_inside_startup_grace_is_not_a_fault(cfg):
    sys, state, doc = make(cfg)
    sys.gateway = "booting"
    state.record_restart(sys.now() - timedelta(seconds=30))
    r = checks.check_gateway(sys, cfg, state.last_restart())
    assert r.status is Status.STARTING and r.healthy
    doc.run_once()
    assert not sys.called("gateway restart")


def test_gateway_refused_vs_wedged(cfg):
    sys = FakeSystem()
    sys.gateway = "down"
    assert checks.check_gateway(sys, cfg, None).symptom == "gateway_down"
    sys.gateway = "wedged"
    assert checks.check_gateway(sys, cfg, None).symptom == "gateway_unresponsive"


def test_tailscale_states(cfg):
    sys = FakeSystem()
    sys.tailscale = {"BackendState": "NeedsLogin"}
    assert checks.check_tailscale(sys, cfg, None).symptom == "tailscale_needs_login"
    sys.tailscale = {"BackendState": "Stopped"}
    assert checks.check_tailscale(sys, cfg, None).symptom == "tailscale_stopped"
    sys.tailscale = {"BackendState": "Running"}
    sys.serve = "{}"
    assert checks.check_tailscale(sys, cfg, None).symptom == "tailscale_serve_missing"


def oauth(*profiles, routes=()):
    return {"auth": {"oauth": {"profiles": list(profiles)}, "runtimeAuthRoutes": list(routes)}}


def test_model_auth_states(cfg):
    sys = FakeSystem()
    sys.models = oauth({"provider": "openai", "status": "expiring"})
    assert checks.check_model_auth(sys, cfg, None).symptom == "model_auth_expiring"
    sys.models = oauth({"provider": "openai", "status": "error", "reasonCode": "refresh_failed"})
    assert checks.check_model_auth(sys, cfg, None).symptom == "model_auth_failed"
    # one broken profile does not matter while another profile of the provider works
    sys.models = oauth(
        {"provider": "openai", "status": "ok"},
        {"provider": "openai", "status": "expired"},
    )
    assert checks.check_model_auth(sys, cfg, None).status is Status.OK


def test_laptop_case_runtime_unavailable_is_not_a_sign_in_problem(cfg):
    """2026-12-11: `models status --check` exited 1 because of the codex runtime route,
    while the ChatGPT sign-in was fine (expires in 10d) and chat worked."""
    sys, _, doc = make(cfg)
    sys.models = oauth(
        {"provider": "openai", "status": "ok", "expiresAt": 1} | {"profileId": "openai:default"},
        routes=[
            {
                "provider": "openai",
                "runtime": "codex",
                "status": "unavailable",
                "authStatus": "usable",
                "runtimeStatus": "unavailable",
                "runtimeDetail": 'No enabled plugin owns agent harness "codex"',
            }
        ],
    )
    r = checks.check_model_auth(sys, cfg, None)
    assert r.symptom == "model_runtime_unavailable" and r.status is Status.DEGRADED
    doc.run_once()
    doc.run_once()
    assert notified(sys) == []
    assert not sys.called("-EncodedCommand")
    logged = [i for i in incidents(cfg) if i["check"] == "model_auth"]
    assert [i["outcome"] for i in logged] == ["observed"]


def test_unreadable_status_never_asks_for_sign_in(cfg):
    sys, _, doc = make(cfg)
    sys.models = "Error: something odd"
    assert checks.check_model_auth(sys, cfg, None).symptom == "model_auth_unknown"
    doc.run_once()
    assert notified(sys) == []


def test_slow_cli_is_logged_not_reported_as_broken(cfg):
    """2026-12-11: models status took >60 s while other CLI calls ran -> false alarm."""
    sys, _, doc = make(cfg)
    sys.models = "timeout"
    assert checks.check_model_auth(sys, cfg, None).symptom == "openclaw_cli_slow"
    doc.run_once()
    assert notified(sys) == []


def test_missing_cli_is_still_reported(cfg):
    sys, _, doc = make(cfg)
    sys.models = "missing"
    assert checks.check_model_auth(sys, cfg, None).symptom == "openclaw_cli_broken"
    doc.run_once()
    assert notified(sys) != []


# ---------------------------------------------------------------- tier 1


def test_wedged_gateway_is_restarted_and_waits_until_ready(cfg):
    sys, state, doc = make(cfg)
    sys.gateway = "wedged"
    report = doc.run_once()
    gw = [i for i in report.incidents if i.check == "gateway"][0]
    assert gw.outcome == "recovered"
    assert gw.steps[0].action == "重啟 Gateway" and gw.steps[0].ok
    assert "就緒" in gw.steps[0].note
    assert len(state.restarts) == 1
    assert notified(sys) == []  # fixed by itself: no need to bother the owner
    assert incidents(cfg)[0]["outcome"] == "recovered"


def test_one_slow_round_is_noise_two_trigger_restart(cfg):
    sys, state, doc = make(cfg)
    sys.gateway = "slow"
    doc.run_once()
    assert not sys.called("gateway restart")
    doc.run_once()
    assert len(sys.called("gateway restart")) == 1


def test_restart_cap_then_escalate_once(cfg):
    sys, state, doc = make(cfg)
    for i in range(3):
        state.record_restart(sys.now() - timedelta(minutes=10 + i))
    sys.gateway = "wedged"
    report = doc.run_once()
    gw = report.incidents[0]
    assert not sys.called("gateway restart")
    assert gw.outcome == "escalated"
    assert "重新開機" in gw.owner_step
    assert len(notified(sys)) == 0  # gateway is down: OpenClaw channel skipped
    assert sys.called("-EncodedCommand")  # Windows notification instead
    owner_file = (__import__("pathlib").Path(cfg.state_dir) / "owner-actions.md").read_text(
        encoding="utf-8"
    )
    assert "你要做的唯一一步" in owner_file
    # next round: same fault, no second notification within renotify window
    sys.calls.clear()
    report = doc.run_once()
    assert report.incidents[0].outcome == "suppressed"
    assert not sys.called("-EncodedCommand")


def test_restart_fails_then_doctor_fix_tier2(cfg):
    cfg.allow_doctor_fix = True  # opt-in only
    sys, state, doc = make(cfg)
    sys.gateway = "down"
    sys.restart_rc = 1  # start fails...

    real_run = sys.run

    def run(cmd, timeout_s):
        if "doctor --fix" in " ".join(cmd):
            sys.restart_rc = 0  # ...until doctor repairs the config
        return real_run(cmd, timeout_s)

    sys.run = run
    report = doc.run_once()
    gw = report.incidents[0]
    assert [s.tier for s in gw.steps] == [1, 2]
    assert gw.outcome == "recovered"


def test_restart_fails_without_doctor_fix_escalates(cfg):
    sys, state, doc = make(cfg)
    sys.gateway = "down"
    sys.restart_rc = 1
    gw = doc.run_once().incidents[0]
    assert not any("doctor --fix" in " ".join(c) for c in sys.calls)
    assert gw.outcome == "escalated"


# ---------------------------------------------------------------- tier 2 / 3


def test_gh_missing_is_reinstalled(cfg):
    sys, _, doc = make(cfg)
    sys.gh_installed = False
    report = doc.run_once()
    inc = [i for i in report.incidents if i.check == "github"][0]
    assert inc.outcome == "recovered"
    assert sys.called("GitHub.cli")


def test_gh_logged_out_escalates_with_one_step_via_openclaw(cfg):
    sys, _, doc = make(cfg)
    sys.gh_rc = 1
    report = doc.run_once()
    inc = [i for i in report.incidents if i.check == "github"][0]
    assert inc.outcome == "escalated"
    assert "gh-login.ps1" in inc.owner_step
    assert len(notified(sys)) == 1  # gateway is fine, so the owner hears it in OpenClaw


def test_login_problems_are_never_automated(cfg):
    sys, _, doc = make(cfg)
    sys.models = oauth({"provider": "openai", "status": "missing"})
    sys.tailscale = {"BackendState": "NeedsLogin"}
    report = doc.run_once()
    escalated = {i.symptom for i in report.incidents if i.outcome == "escalated"}
    assert escalated == {"model_auth_failed", "tailscale_needs_login"}
    ran = [c for c in sys.calls if c[:3] != ["openclaw", "system", "event"]]
    assert not any("auth login" in " ".join(c) for c in ran)
    assert not any(c[1:] == ["up"] for c in ran)


def test_tailscale_stopped_reconnects(cfg):
    sys, _, doc = make(cfg)
    sys.tailscale = {"BackendState": "Stopped"}
    report = doc.run_once()
    assert report.incidents[0].outcome == "recovered"


def test_disk_low_cleans_temp(cfg):
    sys, _, doc = make(cfg)
    sys.disk["D:\\"] = 2.0
    report = doc.run_once()
    inc = [i for i in report.incidents if i.check == "disk"][0]
    assert inc.outcome == "recovered" and sys.cleaned == 1


def test_expiring_login_is_logged_once_without_action(cfg):
    sys, _, doc = make(cfg)
    sys.models = oauth({"provider": "openai", "status": "expiring"})
    doc.run_once()
    doc.run_once()
    logged = [i for i in incidents(cfg) if i["symptom"] == "model_auth_expiring"]
    assert len(logged) == 1 and logged[0]["outcome"] == "observed"
    assert notified(sys) == []


def test_resolved_after_owner_fixes(cfg):
    sys, state, doc = make(cfg)
    sys.gh_rc = 1
    doc.run_once()
    assert "gh_logged_out" in state.escalations
    sys.gh_rc = 0
    report = doc.run_once()
    assert report.incidents[0].outcome == "resolved"
    assert state.escalations == {}


# ---------------------------------------------------------------- plumbing


def test_state_roundtrip(tmp_path):
    s = DoctorState()
    s.record_restart(T0)
    s.escalations["x"] = {"incident": "INC-1", "notified_at": T0.isoformat()}
    save_state(tmp_path / "s.json", s)
    again = load_state(tmp_path / "s.json")
    assert again.restarts == s.restarts and again.escalations == s.escalations
    assert load_state(tmp_path / "missing.json") == DoctorState()


def test_config_template_loads_and_rejects_typos(tmp_path):
    cfg = load_config(Path(__file__).parent.parent / "config/templates/doctor.example.toml")
    assert cfg.max_restarts_per_hour == 3 and cfg.incident_git_push is False
    bad = tmp_path / "bad.toml"
    bad.write_text("[gateway]\nslow_seconds = 5\n", encoding="utf-8")
    with pytest.raises(ValueError):
        load_config(bad)


def test_toast_command_is_encoded():
    cmd = toast_command("標題 'x'", "內容")
    assert cmd[:4] == ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand"]


def test_incident_commit_but_no_push_by_default(cfg):
    cfg.incident_git_commit = True
    sys, _, doc = make(cfg)
    sys.gh_rc = 1
    doc.run_once()
    assert sys.called("commit -m")
    assert not sys.called(" push")


def test_openclaw_event_is_one_line_with_flags_first(cfg):
    sys, _, doc = make(cfg)
    sys.gh_rc = 1
    doc.run_once()
    cmd = notified(sys)[0]
    assert cmd[1:5] == ["system", "event", "--mode", "now"]
    assert cmd[-2] == "--text"
    text = cmd[-1]
    assert "\n" not in text and not set(text) & set('"%^&|<>')
    assert "你要做的唯一一步" in text


def test_one_line_and_session_key(cfg):
    assert one_line('a\nb & "c" 100%') == "a。b c 100"
    cfg.notify_session_key = "agent:main:main"
    cmd = openclaw_event_command(cfg, "hi")
    assert cmd[3:7] == ["--mode", "now", "--session-key", "agent:main:main"]


def test_subprocess_has_no_window_flag_on_windows(monkeypatch):
    import subprocess

    from ai_workbench.doctor import system as system_mod

    seen = {}
    real_popen = subprocess.Popen

    def fake_popen(cmd, **kw):
        seen.update(kw)
        kw["creationflags"] = 0
        return real_popen(cmd, **kw)

    monkeypatch.setattr(system_mod.subprocess, "Popen", fake_popen)
    res = system_mod.RealSystem().run(["python3", "-c", "print('hi')"], 10)
    assert res.rc == 0 and res.out.strip() == "hi"
    assert seen["creationflags"] == system_mod.NO_WINDOW


def test_timeout_stops_the_command():
    from ai_workbench.doctor import system as system_mod

    res = system_mod.RealSystem().run(["python3", "-c", "import time; time.sleep(30)"], 1)
    assert res.timed_out and res.elapsed_s < 15


def test_doctor_fix_is_off_by_default():
    from ai_workbench.doctor.config import DoctorConfig

    assert DoctorConfig().allow_doctor_fix is False


# ---------------------------------------------------------------- one hidden Gateway

VBS = r"C:\Startup\OpenClaw Gateway.vbs"


def test_down_gateway_starts_through_the_hidden_launcher(cfg):
    cfg.gateway_launcher = VBS
    sys, state, doc = make(cfg)
    sys.gateway = "down"
    report = doc.run_once()
    assert report.incidents[0].outcome == "recovered"
    assert sys.launched == [["wscript.exe", "//B", "//Nologo", VBS]]
    assert not sys.called("gateway start")
    assert len(state.restarts) == 1


def test_second_supervisor_is_never_started(cfg):
    sys, state, doc = make(cfg)
    sys.gateway = "down"
    sys.supervisors = 1  # the Startup item is already booting it
    report = doc.run_once()
    assert not sys.launched and not sys.called("gateway start")
    assert state.restarts == []
    assert "不再多開" in report.incidents[0].steps[0].note


def test_restart_stops_then_relaunches_hidden(cfg):
    cfg.gateway_launcher = VBS
    sys, _, doc = make(cfg)
    sys.gateway, sys.supervisors = "wedged", 1
    assert doc.run_once().incidents[0].outcome == "recovered"
    assert len(sys.launched) == 1 and not sys.called("gateway restart")


def test_restart_falls_back_to_cli_when_stop_fails(cfg):
    cfg.gateway_launcher = VBS
    sys, _, doc = make(cfg)
    sys.gateway, sys.supervisors, sys.stop_rc = "wedged", 1, 1
    doc.run_once()
    assert not sys.launched and len(sys.called("gateway restart")) == 1


def test_watch_waits_for_the_gateway_to_boot(cfg):
    from ai_workbench.doctor.cli import wait_for_boot

    sys, _, _ = make(cfg)
    sys.gateway, sys.boot_left = "down", 400
    wait_for_boot(sys, cfg)
    assert sys.gateway == "ok" and 400 <= sys.t < cfg.boot_grace_s
    assert sys.calls == []

    sys.gateway, sys.t = "down", 0.0  # really dead: give up after the grace
    wait_for_boot(sys, cfg)
    assert sys.t >= cfg.boot_grace_s
