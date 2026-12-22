"""Vendors are swapped in settings: none of these tests touch the code's own table."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from ai_workbench import vendors
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.vendors import FAILED, OK, UNKNOWN

NOW = datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
ACME = """
[vendors.muse]
enabled = false

[vendors.acme]
name = "Acme"
login = ["acme", "login"]
check = ["acme", "whoami"]
signed_out = ["please sign in"]
usage_cmd = ["acme", "quota"]
[vendors.acme.windows.weekly]
left = "limits.0.left"
reset = "limits.0.reset"
"""
ACME_OUT = json.dumps({"limits": [{"left": 60, "reset": "2026-12-24T00:00:00Z"}]})


def _system(answers):
    def run(cmd, t):
        rc, out = answers.get(" ".join(cmd[:2]), (0, "{}"))
        return SimpleNamespace(rc=rc, out=out, err="", timed_out=rc == 124)

    return SimpleNamespace(run=run, now=lambda: NOW)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    path = tmp_path / "secretary.toml"
    path.write_text(ACME, encoding="utf-8")
    cfg = load_config(path)
    cfg.state_dir, cfg.quota_ledger = str(tmp_path / "st"), str(tmp_path / "q.csv")
    return cfg


def test_a_new_vendor_is_read_checked_and_reported_from_settings_alone(cfg, tmp_path):
    cli.refresh_usage(_system({"acme quota": (0, ACME_OUT)}), cfg, scheduled=True)
    ledger = (tmp_path / "q.csv").read_text("utf-8")
    assert ",acme,weekly,daily,40," in ledger and ",muse," not in ledger
    state = json.loads((tmp_path / "st" / "sign-ins.json").read_text("utf-8"))
    assert state["acme"]["seen"] and "muse" not in state and "claude" not in state
    args = SimpleNamespace(action=None, refresh=False)
    text = cli._usage(args, _system({}), cfg)[1]
    assert "Acme\n・每週：已用 40%" in text and "Muse" not in text


def test_gemini_is_ready_but_off():
    gemini = vendors.resolve()["gemini"]
    assert not gemini.enabled and gemini.login
    on = vendors.resolve({"gemini": {"enabled": True}})["gemini"]
    rows, why = vendors.readings(on, '{"anything": 1}', NOW)
    assert rows == [] and "還沒設定" in why


def test_turned_on_gemini_is_unknown_and_never_polled_79(cfg, tmp_path):
    """Google does not support polling its CLI on consumer plans (ADR 0022)."""
    cfg.vendors = {"gemini": {"enabled": True}}
    system, ran = _system({}), []
    run = system.run
    system.run = lambda cmd, t: (ran.append(cmd), run(cmd, t))[1]
    cli.refresh_usage(system, cfg, scheduled=True)
    assert ran and not any("agy" in cmd[0] for cmd in ran)
    assert ",gemini," not in (tmp_path / "q.csv").read_text("utf-8")


@pytest.mark.parametrize(
    ("vid", "rc", "out", "want"),
    [
        ("codex", 0, "Logged in using ChatGPT", OK),
        ("codex", 1, "Not logged in", FAILED),
        ("codex", 1, "some crash", UNKNOWN),
        ("muse", 0, '{"allowance": null, "reason": "server_sent_no_usage"}', OK),
        ("muse", 1, "failed (credential_rejected)", FAILED),
        ("muse", 1, "network", UNKNOWN),
        ("gemini", 0, "", OK),
        ("gemini", 1, "", UNKNOWN),
        ("codex", 0, "", UNKNOWN),
        ("gemini", 124, "", UNKNOWN),
    ],
)
def test_sign_in_status(monkeypatch, vid, rc, out, want):
    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    system = SimpleNamespace(
        now=lambda: NOW,
        run=lambda cmd, t: SimpleNamespace(rc=rc, out=out, err="", timed_out=rc == 124),
    )
    assert vendors.read(system, vendors.resolve()[vid], "openclaw")[2] == want


def test_missing_or_broken_program_is_unknown(monkeypatch):
    def broken(cmd, t):
        raise PermissionError

    system = SimpleNamespace(run=broken, now=lambda: NOW)
    for found in (None, "x"):
        monkeypatch.setattr(vendors.shutil, "which", lambda name, found=found: found)
        rows, why, status = vendors.read(system, vendors.resolve()["muse"], "openclaw")
        assert rows == [] and why and status == UNKNOWN


@pytest.mark.parametrize(
    "bad",
    [
        {"muse": 3},
        {"Bad Name": {}},
        {"local": {}},
        {"muse": {"enabeld": True}},
        {"muse": {"enabled": "true"}},
        {"muse": {"login": "muse login"}},
        {"muse": {"windows": {"hourly": {"used": "x"}}}},
        {"muse": {"windows": {"5h": {"used": "x", "left": "y"}}}},
        {"muse": {"windows": {"5h": {"reset": "x"}}}},
        {"muse": {"windows": {"5h": {"used": "x"}}}},
        {"muse": {"windows": {"5h": {"used": "", "reset": "x"}}}},
    ],
)
def test_mistakes_in_settings_are_named(bad):
    with pytest.raises(ValueError, match="vendors"):
        vendors.resolve(bad)


def test_menu_signs_in_and_never_claims_a_failure_worked(monkeypatch, capsys):
    ran = []

    def run(cmd, **kw):
        ran.append(cmd)
        signed_out = cmd[1:] == ["login", "status"]
        return SimpleNamespace(returncode=int(signed_out), stdout="Not logged in", stderr="")

    monkeypatch.setattr(vendors.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(vendors.subprocess, "run", run)
    picks = iter(["x", "9", "1", "2", ""])
    vendors.menu(vendors.resolve(), "/opt/openclaw", lambda prompt: next(picks))
    out = capsys.readouterr().out
    assert ran[0][0] == "/bin//opt/openclaw"
    assert "ChatGPT（OpenClaw） 登入成功" in out and "Codex 沒有登入成功" in out
    assert "Gemini" not in out


def test_quota_can_be_typed_in_for_any_known_vendor(cfg):
    args = SimpleNamespace(
        action="quota", provider="gemini", window="weekly", pct=5.0, reset="", source="m", note=""
    )
    assert cli._usage(args, _system({}), cfg)[0] == 0
    args.provider = "nobody"
    assert cli._usage(args, _system({}), cfg)[0] == 1


def test_claude_turned_off_is_not_renewed_or_reminded(tmp_path):
    cfg = SecretaryConfig(claude_login_renew=True, vendors={"claude": {"enabled": False}})
    assert not cli._vendor_on(cfg, "claude") and cli._vendor_on(SecretaryConfig(), "claude")


@pytest.mark.parametrize(
    ("providers", "missing", "want"),
    [
        ([{"provider": "openai"}], False, OK),
        ([], True, FAILED),
        ([{"provider": "openai", "error": "HTTP 401"}], True, FAILED),
        ([{"provider": "openai", "error": "Token expired, please sign in"}], True, FAILED),
        ([{"provider": "openai", "error": "refresh token was revoked"}], True, FAILED),
        ([{"provider": "openai", "error": "HTTP 503"}], True, UNKNOWN),
        ([{"provider": "openai", "error": "certificate has expired"}], True, UNKNOWN),
        ([{"provider": "openai", "error": "403 Forbidden"}], True, UNKNOWN),
        ([{"provider": "openai", "windows": []}], True, UNKNOWN),
    ],
)
def test_openclaw_outage_is_not_a_lost_sign_in(providers, missing, want):
    chatgpt = vendors.resolve()["chatgpt"]
    data = {"usage": {"providers": providers}}
    assert vendors.openclaw_sign_in(data, chatgpt, missing) == want
