"""The cloud trial host (#64, #81): what goes in the user data and what may be exposed.

The scripts themselves run on a real OpenClaw in scripts/e2e_cloud_host.sh.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from ai_workbench.secretary import persona
from ai_workbench.secretary.config import load_config

CLOUD = Path(__file__).parents[1] / "deploy" / "cloud"
REF = "0123456789abcdef0123456789abcdef01234567"


def render(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLOUD / "render.py"), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"},
    )


def test_user_data_pins_the_reviewed_commit_and_runs_the_installer():
    out = render("--ref", REF, "--topic", "t" * 30).stdout
    assert out.startswith("#cloud-config\n")
    assert f'--detach, "{REF}"]' in out
    assert "NTFY_TOPIC=" + "t" * 30 in out
    assert out.rstrip().endswith("deploy/cloud/install.sh]")


def test_each_host_gets_its_own_long_topic():
    topics = {re.search(r"NTFY_TOPIC=(\S+)", render("--ref", REF).stdout)[1] for _ in range(2)}
    assert len(topics) == 2
    assert all(len(t) >= 40 for t in topics)


@pytest.mark.parametrize(
    "args",
    [
        ["--ref", "main"],
        ["--ref", REF[:12]],
        ["--ref", REF, "--topic", "short"],
        ["--ref", REF, "--topic", "a" * 30 + "\n  - reboot"],
        ["--ref", REF, "--topic", "$(reboot)" + "a" * 30],
    ],
)
def test_bad_input_is_refused(args):
    res = render(*args)
    assert res.returncode == 2
    assert not res.stdout


def test_cloud_secretary_settings_load_and_keep_to_this_host():
    cfg = load_config(CLOUD / "secretary.cloud.toml")
    assert not cfg.github_enabled  # no GitHub sign-in, so no private repo, in the cloud
    assert not cfg.mail_enabled
    assert not cfg.calendar_enabled
    assert not cfg.backup_push
    assert cfg.usage_refresh_min == 0  # the laptop reads the shared quota
    assert not cfg.data_repo
    for path in (cfg.work_file, cfg.commitments_file, cfg.state_dir, cfg.backup_dir):
        assert path.startswith("/home/aiw/data/")
    who = persona.from_config(cfg)
    assert not who.problems
    assert who.chief == "雲端總管"  # the phone can tell the two hosts apart


def test_gateway_is_private_and_tools_are_narrowed():
    install = (CLOUD / "install.sh").read_text(encoding="utf-8")
    assert "--gateway-bind loopback" in install
    assert "--tailscale serve" in install
    everything = "".join(p.read_text(encoding="utf-8") for p in CLOUD.rglob("*") if p.is_file())
    assert "funnel" not in everything  # funnel would put it on the public internet
    tools = json.loads((CLOUD / "openclaw.cloud.json").read_text(encoding="utf-8"))["tools"]
    assert tools["elevated"]["enabled"] is False
    assert tools["fs"]["workspaceOnly"] is True


def test_scripts_run_on_linux():
    for path in [*CLOUD.rglob("*.sh"), CLOUD.parents[1] / "scripts" / "e2e_cloud_host.sh"]:
        assert b"\r" not in path.read_bytes(), path
    rules = (CLOUD.parents[1] / ".gitattributes").read_text(encoding="utf-8")
    assert "*.sh text eol=lf" in rules
    assert "deploy/cloud/** text eol=lf" in rules
