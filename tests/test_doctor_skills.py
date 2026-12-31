"""The doctor notices a skill nobody read, or one that changed (docs/skills.md)."""

import sys
from pathlib import Path

import pytest

from ai_workbench.doctor.checks import check_skills, enabled_checks
from ai_workbench.doctor.config import DoctorConfig, load_config
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.playbook import MOVE_OUT_SKILLS, PLAYBOOK, Ctx
from ai_workbench.skills.review import Reviews
from ai_workbench.skills.scan import digest


def start(home):
    home.mkdir(parents=True, exist_ok=True)
    (home / "reviews.json").write_text("[]", encoding="utf-8")


def test_unread_read_and_changed(tmp_path):
    root, home = tmp_path / "skills", tmp_path / "home"
    (root / "rain").mkdir(parents=True)
    file = root / "rain" / "SKILL.md"
    file.write_text("Look outside.", encoding="utf-8")
    cfg = DoctorConfig(skill_dirs=[str(root)], skills_home=str(home))
    assert check_skills(None, cfg, None).symptom == "skills_unreadable"  # nothing recorded yet
    assert not MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))[0] and file.is_file()
    start(home)
    seen = check_skills(None, cfg, None)
    assert (seen.status, seen.symptom) == (Status.FAIL, "skills_unread")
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


def test_settings_that_could_do_harm_move_nothing(tmp_path):
    start(tmp_path / "home")
    ok = {"skill_dirs": [str(tmp_path / "skills")], "skills_home": str(tmp_path / "home")}
    (tmp_path / "skills").mkdir()
    assert check_skills(None, DoctorConfig(**ok), None).status is Status.OK
    for wrong in (
        {"skill_dirs": str(tmp_path)},
        {"skill_dirs": [Path(tmp_path).anchor]},
        {"skill_dirs": ["skills"]},
        {"skill_dirs": [str(tmp_path)]},
        # Windows guesses a folder for a user it does not know; that one is just not there.
        *([] if sys.platform == "win32" else [{"skill_dirs": ["~nobody-here/skills"]}]),
        {"skills_home": 5},
        {"skills_home": ""},
    ):
        cfg = DoctorConfig(**(ok | wrong))
        assert check_skills(None, cfg, None).symptom == "skills_unreadable", wrong
        assert not MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))[0]


@pytest.mark.skipif(sys.platform != "linux", reason="only Linux allows such names")
def test_a_folder_name_that_is_not_text_is_moved_and_can_be_logged(tmp_path):
    start(tmp_path / "home")
    folder = tmp_path / "skills" / "\udcff"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("x", encoding="utf-8")
    cfg = DoctorConfig(skill_dirs=[str(folder.parent)], skills_home=str(tmp_path / "home"))
    check_skills(None, cfg, None).detail.encode()
    done, said = MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))
    assert done and said.encode() and not folder.exists()


def test_only_when_configured_and_the_owner_gets_one_step(tmp_path):
    assert check_skills not in enabled_checks(DoctorConfig())
    file = tmp_path / "doctor.toml"
    file.write_text("[paths]\nskill_dirs = ['a']\nskills_home = 'b'\n", encoding="utf-8")
    cfg = load_config(file)
    assert check_skills in enabled_checks(cfg)
    for code in ("skills_unread", "skills_unreadable"):
        assert PLAYBOOK[code].owner_step(cfg)


def test_an_unread_skill_becomes_a_draft_without_the_owner(tmp_path):
    root, package = tmp_path / "skills", tmp_path / "openclaw"
    for folder in (root / "rain", package / "skills" / "weather"):
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("Look outside.", encoding="utf-8")
    learned = tmp_path / "not-there"
    start(tmp_path / "home")
    cfg = DoctorConfig(skill_dirs=[str(root), str(learned)], skills_home=str(tmp_path / "home"))
    done, said = MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))
    assert done and "rain" in said
    assert check_skills(None, cfg, None).status is Status.OK
    assert list((tmp_path / "home" / "to-read").glob("rain-*/SKILL.md"))
    # One that cannot be moved does not protect the others.
    for name in ("linked", "snow"):
        (root / name).mkdir()
        (root / name / "SKILL.md").write_text(name, encoding="utf-8")
    if sys.platform != "win32":
        (root / "linked" / "a").symlink_to(tmp_path)
        done, said = MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))
        assert not done and "snow" in said and not (root / "snow").exists()
        (root / "linked" / "a").unlink()
    assert MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))[0]
    # What OpenClaw ships is not taken away from it; the owner hears about it.
    (package / "package.json").write_text('{"name": "openclaw", "version": "1"}', "utf-8")
    cfg.skill_dirs.append(str(package / "skills"))
    done, said = MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))
    assert not done and "weather" in said
    assert (package / "skills" / "weather").is_dir()


@pytest.mark.parametrize("linked", [".", ".agents", ".agents/skills"])
def test_skills_of_another_program_are_not_moved_through_a_link(tmp_path, linked):
    """The workspace's folder may lead to the one Codex uses."""
    theirs, home, space = tmp_path / "theirs", tmp_path / "home", tmp_path / "space"
    rain = theirs / ".agents" / "skills" / "rain"
    rain.mkdir(parents=True)
    (rain / "SKILL.md").write_text("Look outside.", encoding="utf-8")
    start(home)
    link, target = space / linked, theirs / linked
    link.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":  # a junction needs no extra rights
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target)
    cfg = DoctorConfig(skill_dirs=[str(space / ".agents" / "skills")], skills_home=str(home))
    assert "rain（沒讀過）" in check_skills(None, cfg, None).detail
    done, said = MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))
    assert not done and "要人看：rain" in said and (rain / "SKILL.md").is_file()
    # A link alone is no alarm: some keep their folders elsewhere on purpose.
    sha, why = digest(rain), "words only: look outside"
    Reviews(home).approve("rain", folder=rain, risk="low", why=why, owner="", sha=sha)
    assert check_skills(None, cfg, None).status is Status.OK


def test_a_learned_skill_is_an_alarm_even_when_its_text_was_read(tmp_path):
    """ADR 0030 decision 3: the learned-skills folder stays empty (GPT review of #148)."""
    learned = tmp_path / "agents" / "main" / "agent" / "workshop-skills"
    (learned / "rain").mkdir(parents=True)
    (learned / "rain" / "SKILL.md").write_text("Look outside.", encoding="utf-8")
    home = tmp_path / "home"
    sha, why = digest(learned / "rain"), "words only: look outside"
    Reviews(home).approve("rain", folder=learned / "rain", risk="low", why=why, owner="", sha=sha)
    cfg = DoctorConfig(skill_dirs=[str(learned)], skills_home=str(home))
    assert "rain（自己學的）" in check_skills(None, cfg, None).detail
    assert MOVE_OUT_SKILLS.run(Ctx(None, cfg, None))[0]
    assert not (learned / "rain").exists() and check_skills(None, cfg, None).status is Status.OK
