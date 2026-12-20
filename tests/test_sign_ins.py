from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_workbench.secretary import sign_ins
from ai_workbench.secretary.sign_ins import FAILED, OK, UNKNOWN

NOW = datetime(2026, 12, 20, 9, 0)


def _run(state, rounds, start=NOW):
    """One check an hour, then the reminder, as the watcher does. Returns the pushes."""
    sent = []

    def send(title, how):
        sent.append((title, how))
        return True

    for i, result in enumerate(rounds):
        sign_ins.record(state, {"muse": result})
        sign_ins.remind(state, start + timedelta(minutes=i), send)
    return sent


def test_three_failures_in_a_row_push_once_a_day(tmp_path):
    s = tmp_path / "s.json"
    assert _run(s, [OK, FAILED, FAILED]) == []
    sent = _run(s, [FAILED, FAILED, FAILED])
    assert len(sent) == 1 and "Muse" in sent[0][0] and "重新登入 AI" in sent[0][1]
    assert len(_run(s, [FAILED, FAILED], NOW + timedelta(days=1))) == 1
    assert _run(s, [OK, FAILED, FAILED], NOW + timedelta(days=2)) == []


def test_hiccups_and_unknowns_never_push(tmp_path):
    assert _run(tmp_path / "s.json", [OK, FAILED, FAILED, OK, UNKNOWN, FAILED, FAILED]) == []


def test_never_signed_in_is_not_reported(tmp_path):
    assert _run(tmp_path / "s.json", [FAILED] * 10) == []


def test_failed_push_is_retried(tmp_path):
    s = tmp_path / "s.json"
    for result in (OK, FAILED, FAILED, FAILED):
        sign_ins.record(s, {"codex": result})
    assert sign_ins.remind(s, NOW, lambda *a: False) == []
    assert sign_ins.remind(s, NOW, lambda *a: True) == ["codex"]


@pytest.mark.parametrize(
    "text", ["{", "[]", '{"muse": 3}', '{"muse": {"seen": true, "fails": "x"}}']
)
def test_odd_state_file_is_survived(tmp_path, text):
    s = tmp_path / "s.json"
    s.write_text(text, encoding="utf-8")
    assert sign_ins.remind(s, NOW, lambda *a: True) == []
    sign_ins.record(s, {"muse": FAILED})


@pytest.mark.parametrize(
    ("rc", "out", "want"),
    [
        (0, "Logged in using ChatGPT", OK),
        (1, "Not logged in", FAILED),
        (1, "some crash", UNKNOWN),
        (0, "", UNKNOWN),
    ],
)
def test_codex_status(monkeypatch, rc, out, want):
    monkeypatch.setattr(sign_ins.shutil, "which", lambda name: name)
    system = SimpleNamespace(run=lambda cmd, t: SimpleNamespace(rc=rc, out="", err=out))
    assert sign_ins.codex_status(system) == want


def test_codex_that_cannot_start_is_unknown(monkeypatch):
    def broken(cmd, t):
        raise PermissionError

    monkeypatch.setattr(sign_ins.shutil, "which", lambda name: name)
    assert sign_ins.codex_status(SimpleNamespace(run=broken)) == UNKNOWN


def test_only_the_watcher_counts_failures(tmp_path, monkeypatch):
    from datetime import UTC

    from ai_workbench.secretary import cli
    from ai_workbench.secretary.config import SecretaryConfig

    def run(cmd, t):
        ok = "usage" not in cmd[1:2]
        out = "credential_rejected" if not ok else "{}" if "--json" in cmd else "Logged in"
        return SimpleNamespace(rc=0 if ok else 1, out=out, err="", timed_out=False)

    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    system = SimpleNamespace(run=run, now=lambda: datetime(2026, 12, 20, tzinfo=UTC))
    cfg = SecretaryConfig(state_dir=str(tmp_path), quota_ledger=str(tmp_path / "q.csv"))
    state = tmp_path / "sign-ins.json"
    cli.refresh_usage(system, cfg)
    assert not state.exists()
    cli.refresh_usage(system, cfg, scheduled=True)
    data = sign_ins._load(state)
    assert data["muse"]["fails"] == 1 and data["codex"]["seen"] and data["chatgpt"]["fails"] == 1


@pytest.mark.parametrize(
    ("rc", "out", "want"),
    [
        (0, '{"allowance": null, "reason": "server_sent_no_usage"}', OK),
        (1, "failed (credential_rejected)", FAILED),
        (1, "network", UNKNOWN),
    ],
)
def test_muse_sign_in_from_usage(monkeypatch, rc, out, want):
    from datetime import UTC

    from ai_workbench.secretary import cli

    monkeypatch.setattr(cli.shutil, "which", lambda name: name)
    system = SimpleNamespace(
        now=lambda: datetime(2026, 12, 20, tzinfo=UTC),
        run=lambda cmd, t: SimpleNamespace(rc=rc, out=out, err="", timed_out=False),
    )
    rows, why, status = cli._read_muse(system)
    assert rows == [] and why and status == want
