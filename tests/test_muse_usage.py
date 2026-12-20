"""``muse usage --json`` into the ledger. REAL is what the laptop printed on 2026-12-20."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from ai_workbench import vendors
from ai_workbench.secretary import cli
from ai_workbench.secretary.config import SecretaryConfig

REAL = (
    '{"schemaVersion":1,"allowance":{"tier":"Muse Code Everyday Usage",'
    '"window":{"usedPercent":7,"resetsAtMs":1797768786000},'
    '"weekly":{"usedPercent":2,"resetsAtMs":1797811200000},'
    '"asOfMs":1797750790572,"source":"mint"},"reason":null,"hint":null}'
)
MUSE = vendors.resolve()["muse"]
NOW = datetime.fromtimestamp(1797750800, UTC)


def _with(**changes):
    data = json.loads(REAL)
    data["allowance"].update(changes)
    return json.dumps(data)


def test_real_output_gives_both_windows():
    rows, why = vendors.readings(MUSE, REAL, NOW)
    assert why == ""
    assert [(r["window"], r["used_pct"]) for r in rows] == [("5h", "7"), ("weekly", "2")]
    assert rows[0]["reset_at"] == "2026-12-20T12:13+00:00"


def test_idle_window_is_unknown_not_zero():
    text = '{"schemaVersion":1,"allowance":null,"reason":"server_sent_no_usage","hint":"x"}'
    rows, why = vendors.readings(MUSE, text, NOW)
    assert rows == [] and "還沒用過" in why


@pytest.mark.parametrize(
    "bad",
    [
        None,
        3,
        {},
        {"usedPercent": True, "resetsAtMs": 1797768786000},
        {"usedPercent": float("nan"), "resetsAtMs": 1797768786000},
        {"usedPercent": 7, "resetsAtMs": 1},
        {"usedPercent": 7, "resetsAtMs": 1e30},
    ],
)
def test_a_bad_window_is_missing_and_the_other_is_kept(bad):
    rows, why = vendors.readings(MUSE, _with(window=bad), NOW)
    assert [r["window"] for r in rows] == ["weekly"] and "5h" in why


def test_old_or_unreadable_output_gives_nothing():
    assert vendors.readings(MUSE, REAL, NOW + timedelta(hours=2))[0] == []
    assert vendors.readings(MUSE, "Tier: x", NOW)[0] == []
    assert vendors.readings(MUSE, _with(asOfMs=None), NOW)[0] == []


def test_refresh_writes_readings_and_marks_only_the_missing_window(tmp_path, monkeypatch):
    def run(cmd, t):
        out = _with(window=None) if cmd[0] == "muse" else "{}"
        return SimpleNamespace(rc=0, out=out, err="", timed_out=False)

    monkeypatch.setattr(vendors.shutil, "which", lambda name: name)
    cfg = SecretaryConfig(state_dir=str(tmp_path), quota_ledger=str(tmp_path / "q.csv"))
    cli.refresh_usage(SimpleNamespace(run=run, now=lambda: NOW), cfg)
    lines = [x for x in (tmp_path / "q.csv").read_text("utf-8").splitlines() if ",muse," in x]
    assert len(lines) == 2
    assert ",weekly,daily,2," in lines[0] and ",5h,daily,unverified," in lines[1]
