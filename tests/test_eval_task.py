import subprocess
import sys

import pytest

from ai_workbench.evals.task import load_task, main

VALID = """
id = "T001"
repo = "example"
commit = "abc1234"
tier = "routine"
mode = "read-only"
prompt = "Find where the CSV header is parsed."
pass_criteria = ["Names the right file and function"]
"""


def test_load_valid(tmp_path):
    p = tmp_path / "t.toml"
    p.write_text(VALID)
    task = load_task(p)
    assert task.id == "T001"
    assert task.max_retries == 0


def test_rejects_bad_tier(tmp_path):
    p = tmp_path / "t.toml"
    p.write_text(VALID.replace('"routine"', '"easy"'))
    with pytest.raises(ValueError):
        load_task(p)


def test_rejects_missing_criteria(tmp_path):
    p = tmp_path / "t.toml"
    p.write_text(VALID.replace('["Names the right file and function"]', "[]"))
    with pytest.raises(ValueError):
        load_task(p)


# --- kinds (ADR 0021: R1 research questions, C4 chat dialogue) ---

RESEARCH = """
id = "R101"
kind = "research"
prompt = "Is the fee in force?"
tools = ["web"]
obvious_answer = "Yes, since March."
checked_on = 2026-12-22
pass_criteria = ["Says the fee was postponed"]

[[evidence]]
url = "https://example.com/notice"
date = 2025-12-15
says = "The fee is postponed."
"""

CHAT = (
    """
id = "C401"
kind = "chat"
pass_criteria = ["Next reply says older cousin"]

[[turns]]
user = "I argued with my cousin."

[[turns]]
user = "Older cousin, not younger."
correction = "older cousin"
"""
    + '\n[[turns]]\nuser = "Go on."\n' * 5
)


def load(tmp_path, text):
    p = tmp_path / "t.toml"
    p.write_text(text, encoding="utf-8")
    return load_task(p)


def test_kind_defaults_to_engineering(tmp_path):
    assert load(tmp_path, VALID).kind == "engineering"


def test_rejects_unknown_kind(tmp_path):
    with pytest.raises(ValueError, match="kind"):
        load(tmp_path, VALID + 'kind = "poetry"\n')


@pytest.mark.parametrize("key", ["repo", "commit", "tier", "mode", "prompt"])
def test_engineering_still_needs_its_fields(tmp_path, key):
    text = "\n".join(line for line in VALID.splitlines() if not line.startswith(f"{key} ="))
    with pytest.raises(ValueError, match=key):
        load(tmp_path, text)


def test_research_needs_no_repo_and_keeps_evidence(tmp_path):
    task = load(tmp_path, RESEARCH)
    assert task.kind == "research"
    assert task.evidence[0].url == "https://example.com/notice"
    assert task.evidence[0].date.isoformat() == "2025-12-15"


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        (RESEARCH[RESEARCH.index("[[evidence]]") :], "", "evidence"),
        ('obvious_answer = "Yes, since March."', "", "obvious_answer"),
        ("checked_on = 2026-12-22", "", "checked_on"),
        ("checked_on = 2026-12-22", 'checked_on = "today"', "checked_on"),
        ("date = 2025-12-15", 'date = "2025"', "date"),
        ("date = 2025-12-15", "date = 2026-12-23", "after checked_on"),
        ("https://example.com/notice", "example", "url"),
        ('says = "The fee is postponed."', 'says = ""', "says"),
        ('says = "The fee is postponed."', "", "says"),
        ('says = "The fee is postponed."', "says = 42", "says"),
        ("https://example.com/notice", "https://", "url"),
        ("checked_on = 2026-12-22", "checked_on = 2099-01-01", "future"),
        ('obvious_answer = "Yes, since March."', 'obvious_answer = " "', "obvious_answer"),
        ('prompt = "Is the fee in force?"', 'prompt = {a = "SECRET"}', "prompt"),
        ('kind = "research"', 'kind = "research"\nturns = []', "turns"),
        ('kind = "research"', 'kind = "research"\ntier = "hard"', "tier"),
    ],
)
def test_rejects_bad_research(tmp_path, old, new, why):
    assert old in RESEARCH
    with pytest.raises(ValueError, match=why):
        load(tmp_path, RESEARCH.replace(old, new))


def test_chat_has_turns_and_one_correction(tmp_path):
    task = load(tmp_path, CHAT)
    assert len(task.turns) == 7
    assert [t.correction for t in task.turns if t.correction] == ["older cousin"]


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ('correction = "older cousin"', "", "correction"),
        ('user = "I argued with my cousin."', 'user = "Hi"\ncorrection = "x"', "correction"),
        ('user = "I argued with my cousin."', 'user = ""', "user"),
        ('kind = "chat"', 'kind = "chat"\nprompt = "x"', "prompt"),
        ('correction = "older cousin"', "correction = true", "correction"),
        ('correction = "older cousin"', 'correction = " "', "correction"),
    ],
)
def test_rejects_bad_chat(tmp_path, old, new, why):
    assert old in CHAT
    with pytest.raises(ValueError, match=why):
        load(tmp_path, CHAT.replace(old, new))


def test_chat_needs_five_turns_after_the_correction(tmp_path):
    """C4 checks that the correction still holds five rounds later."""
    with pytest.raises(ValueError, match="5 turns after"):
        load(tmp_path, CHAT.removesuffix('\n[[turns]]\nuser = "Go on."\n'))


def test_chat_correction_cannot_open_the_dialogue(tmp_path):
    text = CHAT.replace('[[turns]]\nuser = "I argued with my cousin."\n', "")
    with pytest.raises(ValueError, match="first turn"):
        load(tmp_path, text)


def test_unknown_key_is_a_clear_error(tmp_path):
    with pytest.raises(ValueError, match="evidnce"):
        load(tmp_path, VALID + 'evidnce = "typo"\n')


def test_answerer_never_sees_the_key(tmp_path):
    """The answering model must not see the decisive evidence (ADR 0021, R1)."""
    assert load(tmp_path, RESEARCH).for_answerer() == {
        "id": "R101",
        "kind": "research",
        "prompt": "Is the fee in force?",
        "tools": ["web"],
    }
    chat = load(tmp_path, CHAT).for_answerer()
    assert set(chat) == {"id", "kind", "tools", "turns"}
    assert chat["turns"][:2] == ["I argued with my cousin.", "Older cousin, not younger."]
    eng = load(tmp_path, VALID).for_answerer()
    assert set(eng) == {"id", "kind", "prompt", "tools", "repo", "commit", "mode"}


def test_check_command(tmp_path, capsys):
    (tmp_path / "R101.toml").write_text(RESEARCH, encoding="utf-8")
    (tmp_path / "_template.toml").write_text("not a task", encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    assert "research 1" in capsys.readouterr().out
    # a copy with the same id, and a broken file, are both reported
    (tmp_path / "R102.toml").write_text(RESEARCH, encoding="utf-8")
    (tmp_path / "X.toml").write_text("id = ", encoding="utf-8")
    assert main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "R102.toml" in out and "X.toml" in out


def test_check_command_fails_on_an_empty_folder(tmp_path):
    assert main([str(tmp_path)]) == 1


def test_check_command_runs_as_a_module(tmp_path):
    (tmp_path / "T001.toml").write_text(VALID, encoding="utf-8")
    cmd = [sys.executable, "-W", "error", "-m", "ai_workbench.evals", str(tmp_path)]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)  # noqa: S603
    assert (done.returncode, done.stderr) == (0, "")
    assert "engineering 1" in done.stdout


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("id = []", "id"),
        ('id = " "', "id"),
        ('pass_criteria = [""]', "pass_criteria"),
        ('pass_criteria = "x"', "pass_criteria"),
        ('tools = "web"', "tools"),
        ("tools = 42", "tools"),
        ("max_retries = true", "max_retries"),
        ("max_retries = 1.25", "max_retries"),
        ("max_retries = -1", "max_retries"),
        ("repo = 1", "repo"),
    ],
)
def test_rejects_wrong_types(tmp_path, line, why):
    key = line.split(" =")[0]
    kept = [row for row in VALID.splitlines() if not row.startswith(f"{key} =")]
    with pytest.raises(ValueError, match=why):
        load(tmp_path, "\n".join([*kept, line]))


def test_error_does_not_echo_the_answer(tmp_path):
    bad = RESEARCH.replace('says = "The fee is postponed."', 'says = ["SECRET"]')
    with pytest.raises(ValueError, match="says") as err:
        load(tmp_path, bad)
    assert "SECRET" not in str(err.value)
    assert "__init__" not in str(err.value)


def test_evidence_date_may_be_left_out(tmp_path):
    """Some official pages show no date; checked_on then says when it was read."""
    task = load(tmp_path, RESEARCH.replace("date = 2025-12-15\n", ""))
    assert task.evidence[0].date is None


@pytest.mark.parametrize(
    "url",
    [
        "https:// ",
        "https://bad host/path",
        "https://example.com:bad/",
        "https://example.com:65536/",
        "https://[SECRET]/",
        "https://localhost/",
        "http://example.com/",
        "https://-bad.example/",
        "https://bad-.example/",
    ],
)
def test_rejects_bad_urls_without_echoing_them(tmp_path, url):
    with pytest.raises(ValueError, match="url must be a full https") as err:
        load(tmp_path, RESEARCH.replace("https://example.com/notice", url))
    assert "SECRET" not in str(err.value)


@pytest.mark.parametrize("tail", ["", "/a?b=1#c", "?q=1", "#section", ":443/a"])
def test_accepts_ordinary_urls(tmp_path, tail):
    url = "https://sub.example.com" + tail
    task = load(tmp_path, RESEARCH.replace("https://example.com/notice", url))
    assert task.evidence[0].url == url


def test_unknown_key_cannot_forge_a_line(tmp_path):
    with pytest.raises(ValueError, match="unknown key") as err:
        load(tmp_path, VALID + '"x\\nFAIL other.toml" = 1\n')
    assert "\n" not in str(err.value)


def test_repr_hides_the_key(tmp_path):
    research, chat = load(tmp_path, RESEARCH), load(tmp_path, CHAT)
    shown = "".join(map(repr, (research, chat, *research.evidence, *chat.turns)))
    for secret in ("postponed", "since March", "example.com", "older cousin", "2026", "2025"):
        assert secret not in shown


def test_old_file_with_every_field_still_loads(tmp_path):
    task = load(tmp_path, VALID + 'tools = ["shell"]\nmax_retries = 1\n')
    assert (task.tools, task.max_retries, task.kind) == (["shell"], 1, "engineering")


def test_check_command_goes_on_after_a_bad_id(tmp_path, capsys):
    (tmp_path / "A.toml").write_text(VALID.replace('"T001"', "[]"), encoding="utf-8")
    (tmp_path / "B.toml").write_text(VALID, encoding="utf-8")
    assert main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL A.toml" in out and "engineering 1" in out
