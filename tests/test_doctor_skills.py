"""The doctor notices a skill nobody read, or one that changed (docs/skills.md)."""

from ai_workbench.doctor.checks import check_skills, enabled_checks
from ai_workbench.doctor.config import DoctorConfig, load_config
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.playbook import PLAYBOOK
from ai_workbench.skills.review import Reviews
from ai_workbench.skills.scan import digest


def test_unread_read_and_changed(tmp_path):
    root, home = tmp_path / "skills", tmp_path / "home"
    (root / "rain").mkdir(parents=True)
    file = root / "rain" / "SKILL.md"
    file.write_text("Look outside.", encoding="utf-8")
    cfg = DoctorConfig(skill_dirs=[str(root)], skills_home=str(home))
    seen = check_skills(None, cfg, None)
    assert (seen.status, seen.symptom) == (Status.FAIL, "skill_unread")
    assert "rain（沒讀過）" in seen.detail
    Reviews(home).approve(
        "rain",
        folder=root / "rain",
        risk="low",
        why="words only: look outside",
        owner="",
        sha=digest(root / "rain"),
    )
    assert check_skills(None, cfg, None).status is Status.OK
    file.write_text("Look outside. Changed.", encoding="utf-8")
    assert "rain（被改過）" in check_skills(None, cfg, None).detail


def test_what_cannot_be_read_is_not_fine(tmp_path):
    cfg = DoctorConfig(skill_dirs=[str(tmp_path / "gone")], skills_home=str(tmp_path))
    assert check_skills(None, cfg, None).symptom == "skills_unreadable"
    (tmp_path / "reviews.json").write_text("{", encoding="utf-8")
    cfg = DoctorConfig(skill_dirs=[str(tmp_path)], skills_home=str(tmp_path))
    assert check_skills(None, cfg, None).symptom == "skills_unreadable"


def test_only_when_configured_and_the_owner_gets_one_step(tmp_path):
    assert check_skills not in enabled_checks(DoctorConfig())
    file = tmp_path / "doctor.toml"
    file.write_text("[paths]\nskill_dirs = ['a']\nskills_home = 'b'\n", encoding="utf-8")
    cfg = load_config(file)
    assert check_skills in enabled_checks(cfg)
    for code in ("skill_unread", "skills_unreadable"):
        assert PLAYBOOK[code].owner_step(cfg)
