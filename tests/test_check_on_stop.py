"""The Stop hook sends Claude back while code changes are unchecked (guidebook §2.3.2).

Exit 2 = keep working; exit 0 = may stop. It gives up after three tries, and it never
runs project code itself: hooks run outside the sandbox and skip the permission rules.
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / ".claude" / "hooks" / "check_on_stop.py"
_spec = importlib.util.spec_from_file_location("check_on_stop", HOOK)
hook = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hook)


def _git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "commit.gpgsign", "false")
    (root / "app.py").write_text("x = 1\n", encoding="utf-8")
    (root / "notes.md").write_text("hi\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "base")
    _git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setattr(hook, "lint_problems", lambda root: "")
    return root


def _run_pytest(repo, test_code, *args):
    """Runs the real conftest hooks in a small project."""
    (repo / ".claude" / "hooks").mkdir(parents=True)
    shutil.copy(HOOK, repo / ".claude" / "hooks")
    (repo / "tests").mkdir()
    shutil.copy(ROOT / "tests" / "conftest.py", repo / "tests")
    (repo / "tests" / "test_a.py").write_text(test_code, encoding="utf-8")
    (repo / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    (repo / ".gitignore").write_text("__pycache__/\n.pytest_cache/\n", encoding="utf-8")
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", *args], cwd=repo, capture_output=True, text=True
    )


def _stop(repo, monkeypatch, capsys, again=False, session="s1"):
    event = {"session_id": session, "cwd": str(repo), "stop_hook_active": again}
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(repo))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(event)))
    code = hook.main()
    out = capsys.readouterr()
    return code, out.out, out.err


def test_nothing_changed_may_stop(repo, monkeypatch, capsys):
    assert _stop(repo, monkeypatch, capsys) == (0, "", "")


def test_documents_alone_do_not_ask_for_a_test_run(repo, monkeypatch, capsys):
    (repo / "notes.md").write_text("changed\n", encoding="utf-8")
    assert _stop(repo, monkeypatch, capsys)[0] == 0


@pytest.mark.parametrize("name", ["app.py", "new.py"])
def test_untested_change_is_sent_back_with_exit_2(repo, monkeypatch, capsys, name):
    (repo / name).write_text("x = 2\n", encoding="utf-8")
    code, _, err = _stop(repo, monkeypatch, capsys)
    assert code == 2  # 1 would count as a broken hook and let Claude finish
    assert "pytest" in err


def test_deleted_and_committed_changes_count_too(repo, monkeypatch, capsys):
    (repo / "app.py").unlink()
    _git(repo, "commit", "-qam", "drop")
    assert _stop(repo, monkeypatch, capsys)[0] == 2


def test_tested_change_may_stop_also_after_commit(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    assert _stop(repo, monkeypatch, capsys)[0] == 0
    _git(repo, "commit", "-qam", "change")
    assert _stop(repo, monkeypatch, capsys)[0] == 0


def _only_staged(repo, name="app.py"):
    """Stage a change, then put the folder back, so only the index still has it."""
    path = repo / name
    before = path.read_bytes() if path.exists() else None
    path.write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", name)
    if before is None:
        path.unlink()
    else:
        path.write_bytes(before)


@pytest.mark.parametrize("committed", [False, True])
@pytest.mark.parametrize("name", ["app.py", "new.py"])
def test_a_change_only_in_the_index_is_noticed(repo, monkeypatch, capsys, name, committed):
    _only_staged(repo, name)
    if committed:  # the folder still has the old version, so tests cannot see it now either
        _git(repo, "commit", "-qm", "staged only")
    hook.record_tests_passed(repo, hook.fingerprint(repo))  # that run saw the old version
    code, _, err = _stop(repo, monkeypatch, capsys)
    assert code == 2 and name in err


@pytest.mark.parametrize("committed", [False, True])
def test_a_file_dropped_from_git_but_left_in_the_folder_is_noticed(
    repo, monkeypatch, capsys, committed
):
    _git(repo, "rm", "-q", "--cached", "app.py")  # tests still see app.py, a clone will not
    if committed:
        _git(repo, "commit", "-qm", "drop")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    code, _, err = _stop(repo, monkeypatch, capsys)
    assert code == 2 and "app.py" in err


@pytest.mark.parametrize("committed", [False, True])
def test_a_file_replaced_by_a_folder_is_an_ordinary_change(repo, monkeypatch, capsys, committed):
    (repo / "app.py").unlink()
    (repo / "app.py").mkdir()
    (repo / "app.py" / "main.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "-A")
    if committed:
        _git(repo, "commit", "-qm", "folder")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    assert _stop(repo, monkeypatch, capsys)[0] == 0


@pytest.mark.skipif(sys.platform != "linux", reason="other systems refuse such names")
def test_a_name_that_is_not_utf_8_can_be_reported(repo):
    name = os.fsdecode(b"bad\xff.py")
    (repo / name).write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", name)
    (repo / name).unlink()
    (repo / "ruff.toml").write_text("", encoding="utf-8")
    event = json.dumps({"session_id": "s", "cwd": str(repo)})
    done = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=event.encode(),
        capture_output=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(repo)},
    )
    assert done.returncode == 2 and b"bad\\udcff.py" in done.stderr


def test_a_commit_undone_only_in_the_folder_and_the_index_is_noticed(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change")
    _git(repo, "checkout", "-q", "origin/main", "--", "app.py")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    code, _, err = _stop(repo, monkeypatch, capsys)
    assert code == 2 and "app.py" in err
    _git(repo, "commit", "-qam", "undo")  # now all three agree with main
    assert _stop(repo, monkeypatch, capsys) == (0, "", "")


def test_giving_up_on_a_staged_change_does_not_cover_a_later_one(repo, monkeypatch, capsys):
    _only_staged(repo)
    assert [_stop(repo, monkeypatch, capsys, again=n > 0)[0] for n in range(5)] == [2, 2, 2, 0, 0]
    (repo / "app.py").write_text("x = 3\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    assert _stop(repo, monkeypatch, capsys)[0] == 2


def test_staged_documents_alone_may_stop(repo, monkeypatch, capsys):
    _only_staged(repo, "notes.md")
    (repo / "notes.md").write_text("hi\n", encoding="utf-8")
    assert _stop(repo, monkeypatch, capsys)[0] == 0


def test_staging_a_tested_change_or_part_of_it_needs_no_new_run(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "app.py")
    (repo / "app.py").write_text("x = 2\ny = 3\n", encoding="utf-8")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    assert _stop(repo, monkeypatch, capsys)[0] == 0  # the owner may stage in parts
    _git(repo, "add", "app.py")
    assert _stop(repo, monkeypatch, capsys)[0] == 0


def test_edit_after_the_test_run_needs_a_new_run(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    (repo / "app.py").write_text("x = 3\n", encoding="utf-8")
    assert _stop(repo, monkeypatch, capsys)[0] == 2


def test_lint_problem_is_sent_back_even_when_tests_passed(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    hook.record_tests_passed(repo, hook.fingerprint(repo))
    monkeypatch.setattr(hook, "lint_problems", lambda root: "app.py:1: F401 unused")
    code, _, err = _stop(repo, monkeypatch, capsys)
    assert code == 2
    assert "F401" in err


def test_gives_up_after_three_tries_and_tells_the_owner(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    codes = [_stop(repo, monkeypatch, capsys, again=i > 0)[0] for i in range(3)]
    assert codes == [2, 2, 2]
    code, out, _ = _stop(repo, monkeypatch, capsys, again=True)
    assert code == 0
    assert "systemMessage" in json.loads(out)
    # the same unchanged files do not start another round in the next turn
    assert _stop(repo, monkeypatch, capsys)[0] == 0
    # a new edit does
    (repo / "app.py").write_text("x = 3\n", encoding="utf-8")
    assert _stop(repo, monkeypatch, capsys)[0] == 2


def test_edits_between_tries_cannot_extend_the_three_tries(repo, monkeypatch, capsys):
    codes = []
    for i in range(4):
        (repo / "app.py").write_text(f"x = {i + 10}\n", encoding="utf-8")
        codes.append(_stop(repo, monkeypatch, capsys, again=i > 0)[0])
    assert codes == [2, 2, 2, 0]


def test_a_new_problem_does_not_start_the_count_again(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    assert [_stop(repo, monkeypatch, capsys, again=n > 0)[0] for n in range(3)] == [2, 2, 2]
    hook.record_tests_passed(repo, hook.fingerprint(repo))  # that one is solved
    monkeypatch.setattr(hook, "lint_problems", lambda root: "app.py:1: F401 unused")
    code, out, _ = _stop(repo, monkeypatch, capsys, again=True)
    assert code == 0 and "F401" in json.loads(out)["systemMessage"]


def test_sessions_count_their_own_tries(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    for i in range(3):
        _stop(repo, monkeypatch, capsys, again=i > 0)
    assert _stop(repo, monkeypatch, capsys, session="s2")[0] == 2


def test_without_origin_main_the_owner_hears_that_nothing_was_checked(repo, monkeypatch, capsys):
    (repo / "app.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "commit", "-qam", "change")
    _git(repo, "update-ref", "-d", "refs/remotes/origin/main")
    code, out, _ = _stop(repo, monkeypatch, capsys)
    assert code == 0
    assert "systemMessage" in json.loads(out)


def test_a_program_lying_in_the_project_is_not_found(repo, monkeypatch, tmp_path):
    fake = repo / ("ruff.exe" if sys.platform == "win32" else "ruff")
    fake.write_text("", encoding="utf-8")
    fake.chmod(0o755)
    monkeypatch.chdir(repo)
    for path in (str(tmp_path), ".", str(repo), os.pathsep.join([".", "", str(tmp_path)])):
        monkeypatch.setenv("PATH", path)
        assert hook._tool("ruff") is None


def test_files_that_may_hold_logins_are_never_opened(repo, monkeypatch):
    names = ["auth-backup.json", ".env.local", "secrets/a.txt", "server.key"]
    (repo / "secrets").mkdir()
    for name in names:
        (repo / name).write_text("x", encoding="utf-8")
    opened = []
    real = Path.open
    monkeypatch.setattr(Path, "open", lambda p, *a, **k: opened.append(p.name) or real(p, *a, **k))
    assert hook.fingerprint(repo)
    assert opened == []
    before = hook.fingerprint(repo)
    (repo / "server.key").write_text("longer", encoding="utf-8")
    assert hook.fingerprint(repo) != before


def test_a_folder_swapped_for_a_link_is_not_followed(repo, tmp_path, monkeypatch):
    (repo / "conf").mkdir()
    (repo / "conf" / "a.txt").write_text("in", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "conf")
    _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "a.txt").write_text("private", encoding="utf-8")
    shutil.rmtree(repo / "conf")
    if sys.platform == "win32":  # a junction needs no special rights
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(repo / "conf"), str(outside)],
            check=True,
            capture_output=True,
        )
    else:
        (repo / "conf").symlink_to(outside)
    opened = []
    real = Path.open
    monkeypatch.setattr(Path, "open", lambda p, *a, **k: opened.append(p.name) or real(p, *a, **k))
    assert hook.fingerprint(repo)
    assert "a.txt" not in opened


def test_a_failing_full_run_is_not_recorded(repo):
    done = _run_pytest(repo, "def test_one():\n    assert False\n")
    assert done.returncode == 1
    assert not hook.tests_passed(repo, hook.fingerprint(repo))


def test_ordinary_names_are_compared_by_contents():
    for name in ("src/id_generator.py", "src/auth.py", "tests/test_credentials.py", "tokens.py"):
        assert not hook.PRIVATE.search(name)


def test_a_link_counts_by_its_target_name_not_its_contents(repo, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("one", encoding="utf-8")
    try:
        (repo / "link").symlink_to(outside)
    except OSError:
        pytest.skip("this Windows account may not create links")
    before = hook.fingerprint(repo)
    outside.write_text("two", encoding="utf-8")
    assert hook.fingerprint(repo) == before


def test_a_broken_hook_never_traps_the_session(tmp_path, monkeypatch, capsys):
    code, out, _ = _stop(tmp_path, monkeypatch, capsys)  # not a git repository
    assert code == 0
    assert "systemMessage" in json.loads(out)


@pytest.mark.skipif(shutil.which("ruff") is None, reason="ruff not on PATH")
def test_lint_runs_ruff_for_real(tmp_path):
    (tmp_path / "bad.py").write_text("import os\n", encoding="utf-8")
    (tmp_path / "ruff.toml").write_text("fix = true\n", encoding="utf-8")
    assert "F401" in hook.lint_problems(tmp_path)
    assert "import os" in (tmp_path / "bad.py").read_text(encoding="utf-8")  # only reads
    (tmp_path / "bad.py").write_text("x = 1\n", encoding="utf-8")
    assert hook.lint_problems(tmp_path) == ""


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ([], True),
        (["-k", "one"], False),
        (["tests/test_a.py"], False),
        (["--co"], False),
        (["--fixtures"], False),
        (["--setup-plan"], False),
        (["-o", "testpaths=tests"], False),
    ],
)
def test_only_a_full_green_pytest_run_is_recorded(repo, args, expected):
    """Runs the real conftest hooks in a small project."""
    done = _run_pytest(repo, "def test_one():\n    pass\n", *args)
    assert done.returncode == 0, done.stdout + done.stderr
    assert hook.tests_passed(repo, hook.fingerprint(repo)) is expected


def test_settings_register_the_hook():
    settings = json.loads((ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
    commands = [h["command"] for group in settings["hooks"]["Stop"] for h in group["hooks"]]
    assert any("python -I " in c and "check_on_stop.py" in c for c in commands)
