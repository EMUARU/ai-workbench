import pytest


@pytest.fixture(autouse=True)
def _run_in_tmp(tmp_path, monkeypatch):
    """Run every test in its own folder.

    Default settings use relative state folders (``secretary-state``, ``doctor-state``);
    without this, a test that leaves them at the default writes into the repo, and a
    runtime file once got committed that way (PR #32).
    """
    monkeypatch.chdir(tmp_path)
