import contextlib
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STOP_HOOK = ROOT / ".claude" / "hooks" / "check_on_stop.py"
PARTIAL_RUN_OPTIONS = (
    "keyword",
    "markexpr",
    "deselect",
    "ignore",
    "ignore_glob",
    "lf",
    "stepwise",
    "collectonly",
    "setuponly",
    "setupplan",
    "inifilename",  # -c other.ini
    "override_ini",  # -o testpaths=... would shrink a "full" run
)


_run = set()  # tests that really ran: --fixtures and the like end green without any


def _stop_hook():
    spec = importlib.util.spec_from_file_location("check_on_stop_for_pytest", STOP_HOOK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _is_full_run(config) -> bool:
    return config.args_source is pytest.Config.ArgsSource.TESTPATHS and not any(
        config.getoption(name, None) for name in PARTIAL_RUN_OPTIONS
    )


def pytest_runtest_logfinish(nodeid):
    _run.add(nodeid)


def pytest_sessionstart(session):
    _run.clear()
    session.config.stop_hook_mark = ""
    if _is_full_run(session.config):
        with contextlib.suppress(Exception):  # a missing git must not break the tests
            session.config.stop_hook_mark = _stop_hook().fingerprint(ROOT)


def pytest_sessionfinish(session, exitstatus):
    """Tell the Stop hook which version of the files a full green run covered."""
    mark = getattr(session.config, "stop_hook_mark", "")
    if exitstatus == 0 and mark and _run and len(_run) == session.testscollected:
        with contextlib.suppress(Exception):
            hook = _stop_hook()
            if hook.fingerprint(ROOT) == mark:  # nothing was edited during the run
                hook.record_tests_passed(ROOT, mark)


@pytest.fixture(autouse=True)
def _run_in_tmp(tmp_path, monkeypatch):
    """Run every test in its own folder.

    Default settings use relative state folders (``secretary-state``, ``doctor-state``);
    without this, a test that leaves them at the default writes into the repo, and a
    runtime file once got committed that way (PR #32).
    """
    monkeypatch.chdir(tmp_path)
