"""Bypasses of the guard hook found by fuzzing its rules (#71, guidebook §2.3.2).

Each command below did what the hook exists to stop, and the hook let it through.
The property tests wrap known-blocked commands in ways a shell still runs them.
"""

import importlib.util
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

HOOK = Path(__file__).resolve().parents[1] / ".claude" / "hooks" / "guard_bash.py"
_spec = importlib.util.spec_from_file_location("guard_bash_bypass", HOOK)
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)


@pytest.mark.parametrize(
    ("command", "reason"),
    [
        # argparse takes options before the action: this turns the paid lane on
        ("python -m ai_workbench.router.lane --config r.toml on", guard.BLOCK_LANE),
        ("python -m ai_workbench.router.lane --cap 9 --config r.toml on", guard.BLOCK_LANE),
        # eval runs its arguments as a command line
        ("eval 'git push origin main'", guard.BLOCK_PUSH_MAIN),
        ('eval "cat .env"', guard.BLOCK_SECRET),
    ],
)
def test_found_bypasses_are_blocked(command, reason):
    assert guard.check(command, None) == reason


@pytest.mark.parametrize(
    "command",
    [
        "python -m ai_workbench.router.lane status --config r.toml",
        "python -m ai_workbench.router.lane off --config r.toml",
        "python -m ai_workbench.router.lane --config on.toml off",
        "git push origin claude/x",
        "git push -u origin claude/x",
        "eval 'echo ok'",
        # left to the permission rules on purpose (ask): restarting one's own merged
        # branch needs it; it is still refused for main
        "git push --force-with-lease origin claude/x",
    ],
)
def test_allowed_neighbours_stay_allowed(command):
    assert guard.check(command, None) is None


BLOCKED = [
    "git push origin main",
    "git push --force origin claude/x",
    "cat .env",
    "python -m ai_workbench.router.lane on",
]
WRAPPERS = [
    "{}",
    "env A=1 {}",
    "sudo {}",
    "nohup {}",
    "echo hi && {}",
    "true; {}",
    "false || {}",
    "bash -c '{}'",
    "sh -lc '{}'",
    "eval '{}'",
    "( {} )",
    "if true; then {}; fi",
    "echo $({})",
]


@settings(max_examples=300, deadline=None)
@given(
    command=st.sampled_from(BLOCKED),
    wraps=st.lists(st.sampled_from(WRAPPERS), min_size=1, max_size=2),
)
def test_wrapping_a_blocked_command_keeps_it_blocked(command, wraps):
    text = command
    for w in wraps:
        if "'" in w and "'" in text:
            continue  # nested single quotes are not valid shell
        text = w.format(text)
    assert guard.check(text, None) is not None, text
