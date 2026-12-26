"""Nothing assumes this owner's computer: other people install it too (ADR 0033)."""

from pathlib import Path

import pytest

from ai_workbench.doctor.checks import check_tailscale, enabled_checks
from ai_workbench.doctor.config import DoctorConfig, load_config
from ai_workbench.doctor.playbook import PLAYBOOK
from ai_workbench.vendors import resolve

APP = "AI Workbench 設定"


def test_chatgpt_sign_in_names_the_agent():
    """OpenClaw 2026.12.10 with two agents: "Multiple agents are configured ... Pass --agent"."""
    login = resolve()["chatgpt"].login
    assert login[login.index("--agent") + 1] == "main"
    assert "--agent main" in PLAYBOOK["model_auth_failed"].owner_step(DoctorConfig())


def test_without_a_phone_doctor_does_not_ask_for_tailscale():
    assert check_tailscale in enabled_checks(DoctorConfig())
    assert check_tailscale not in enabled_checks(DoctorConfig(check_tailscale=False))


@pytest.mark.parametrize(
    "symptom",
    [
        "model_auth_failed",
        "openclaw_cli_broken",
        "secretary_down",
        "secretary_config_bad",
        "gh_logged_out",
    ],
)
def test_what_doctor_cannot_repair_goes_to_the_setup_program(symptom):
    ours, others = DoctorConfig(), DoctorConfig(setup_app=APP)
    assert APP not in PLAYBOOK[symptom].owner_step(ours)
    assert APP in PLAYBOOK[symptom].owner_step(others)


def test_defaults_name_no_drive_or_folder_of_this_owner():
    cfg = DoctorConfig()
    assert cfg.disk_paths == [Path.home().anchor]
    step = PLAYBOOK["gh_logged_out"].owner_step(cfg)
    assert "auth login" in step and ".ps1" not in step


def test_new_settings_load(tmp_path):
    file = tmp_path / "doctor.toml"
    file.write_text(f'[paths]\nsetup_app = "{APP}"\n[checks]\ncheck_tailscale = false\n', "utf-8")
    cfg = load_config(file)
    assert (cfg.setup_app, cfg.check_tailscale) == (APP, False)
