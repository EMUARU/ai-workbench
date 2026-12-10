import pytest

from ai_workbench.evals.task import load_task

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
