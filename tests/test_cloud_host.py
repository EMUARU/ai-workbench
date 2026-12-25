"""The cloud trial host (#64, #81): what goes in the user data and what may be exposed.

The scripts themselves run on a real OpenClaw in scripts/e2e_cloud_host.sh.
"""

import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from ai_workbench.secretary import persona
from ai_workbench.secretary.commitments import CommitmentStore
from ai_workbench.secretary.config import load_config
from ai_workbench.secretary.work import WorkStore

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
    assert f"checkout --quiet --detach {REF} && bash /opt" in out
    assert "NTFY_TOPIC=" + "t" * 30 in out
    assert out.rstrip().endswith('deploy/cloud/install.sh"]')


@pytest.mark.skipif(not shutil.which("sh") or sys.platform == "win32", reason="needs sh")
@pytest.mark.parametrize("fails", ["clone", "checkout", "nothing"])
def test_installer_runs_only_after_the_reviewed_commit_is_checked_out(tmp_path, fails):
    runs = render("--ref", REF).stdout.split("runcmd:\n")[1].splitlines()
    assert len(runs) == 1  # cloud-init goes on to the next line after a failure
    for name in ("git", "bash"):
        stub = tmp_path / name
        stub.write_text(
            f'#!/bin/sh\necho "{name} $*" >>"{tmp_path}/log"\n'
            f'case "$*" in *"{fails} --quiet"*) exit 1;; esac\n'
        )
        stub.chmod(0o755)
    command = json.loads(runs[0].strip().removeprefix("- "))
    env = {"PATH": f"{tmp_path}:/usr/bin:/bin"}
    subprocess.run(command, env=env, capture_output=True)
    log = (tmp_path / "log").read_text()
    assert ("checkout" in log.replace("--no-checkout", "")) is (fails != "clone")
    assert ("bash " in log) is (fails == "nothing")


def test_records_that_differ_after_a_restore_are_listed(tmp_path):
    now = datetime(2027, 1, 10, 9, tzinfo=UTC)
    for name in ("old", "new"):
        folder = tmp_path / name / "secretary"
        WorkStore(folder / "work.sqlite3").add("都有", [["true"]], now, cwd=str(tmp_path))
        CommitmentStore(folder / "commitments.jsonl").add("繳費", now)
    old = tmp_path / "old" / "secretary"
    WorkStore(old / "work.sqlite3").add("備份後才交辦", [["true"]], now, cwd=str(tmp_path))
    done = CommitmentStore(old / "commitments.jsonl")
    done.done(done.open()[0].id, now)

    def compare(a: str, b: str) -> str:
        return subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                CLOUD / "compare_records.py",
                tmp_path / a,
                tmp_path / b,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        ).stdout

    new = tmp_path / "new" / "secretary"
    CommitmentStore(new / "commitments.jsonl").add("只在備份裡的事", now)
    out = compare("old", "new")
    assert "只在備份裡的事：原本沒有這件，還原後 open" in out
    assert "備份後才交辦" in out
    assert "繳費：原本 done，還原後 open" in out
    assert "都有" not in out
    assert compare("new", "new").strip() == "沒有差別"
    nothing_to_compare = compare("missing", "new")
    assert "對照手機推播" in nothing_to_compare
    assert "都有：原本沒有這件" in nothing_to_compare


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
        here = Path(path)  # Windows puts a drive in front
        assert here.as_posix().removeprefix(here.drive).startswith("/home/aiw/data/")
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


def test_signing_in_to_tailscale_again_keeps_every_setting():
    """`tailscale up` refuses to run when it leaves out a setting made earlier."""
    join = (CLOUD / "join.sh").read_text(encoding="utf-8")
    up = re.search(r"\n +tailscale up (.*?)2>&1", join, re.S)[1]
    kept = re.search(r"\ntailscale set (--\w+)", join)[1]
    assert kept in up


def test_scripts_run_on_linux():
    for path in [*CLOUD.rglob("*.sh"), CLOUD.parents[1] / "scripts" / "e2e_cloud_host.sh"]:
        assert b"\r" not in path.read_bytes(), path
    rules = (CLOUD.parents[1] / ".gitattributes").read_text(encoding="utf-8")
    assert "*.sh text eol=lf" in rules
    assert "deploy/cloud/** text eol=lf" in rules
