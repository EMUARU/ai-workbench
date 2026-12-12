from pathlib import Path

import pytest

from ai_workbench.router import lane as lane_mod
from ai_workbench.router.dispatch import Lane, load_lane, reroute_after_refusal

TEMPLATE = Path(__file__).resolve().parents[1] / "config/templates/router.example.toml"


def _cfg(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config" / "router.toml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def test_template_lane_is_off():
    assert load_lane(TEMPLATE).enabled is False


def test_on_keeps_comments_and_other_sections(tmp_path):
    p = _cfg(tmp_path, TEMPLATE.read_text(encoding="utf-8"))
    before = p.read_text(encoding="utf-8")
    got = lane_mod.switch(p, on=True, provider="OpenRouter")
    after = p.read_text(encoding="utf-8")
    assert got == Lane(provider="openrouter", enabled=True, monthly_cap_usd=5.0)
    assert "# e.g. a hosted open-weight model" in after
    assert after.count("[routes]") == before.count("[routes]")
    # only the lane lines changed
    changed = [a for a, b in zip(after.splitlines(), before.splitlines(), strict=True) if a != b]
    assert all(ln.lstrip().startswith(("enabled", "provider")) for ln in changed)


def test_off_then_on_keeps_custom_cap(tmp_path):
    p = _cfg(tmp_path, TEMPLATE.read_text(encoding="utf-8"))
    lane_mod.switch(p, on=True, cap=3)
    assert lane_mod.switch(p, on=False).monthly_cap_usd == 3
    assert lane_mod.switch(p, on=True) == Lane(provider="", enabled=True, monthly_cap_usd=3)


def test_missing_section_is_added_with_default_cap(tmp_path):
    p = _cfg(tmp_path, 'stale_hours = 6\n\n[routes]\nchat = ["chatgpt"]\n')
    got = lane_mod.switch(p, on=True)
    assert got == Lane(provider="", enabled=True, monthly_cap_usd=5.0)
    assert load_lane(p).enabled


def test_zero_cap_in_file_gets_default_when_turned_on(tmp_path):
    p = _cfg(tmp_path, "[lanes.low_restriction]\nenabled = false\nmonthly_cap_usd = 0\n")
    assert lane_mod.switch(p, on=True).monthly_cap_usd == 5.0


@pytest.mark.parametrize("cap", [0, -1, float("nan")])
def test_bad_cap_rejected_and_file_untouched(tmp_path, cap):
    p = _cfg(tmp_path, "[lanes.low_restriction]\nenabled = false\n")
    with pytest.raises(ValueError):
        lane_mod.switch(p, on=True, cap=cap)
    assert p.read_text(encoding="utf-8") == "[lanes.low_restriction]\nenabled = false\n"


def test_cli_status_shows_spent_and_stops_at_cap(tmp_path, capsys):
    p = _cfg(
        tmp_path, '[lanes.low_restriction]\nprovider = "x"\nenabled = true\nmonthly_cap_usd = 5\n'
    )
    spend = tmp_path / "ledger" / "spend.csv"
    spend.parent.mkdir()
    from datetime import UTC, datetime
    from zoneinfo import ZoneInfo

    month = datetime.now(UTC).astimezone(ZoneInfo("Asia/Taipei")).strftime("%Y-%m")
    spend.write_text(f"month,kind,item,amount_usd\n{month},lane,x,5\n", encoding="utf-8")
    assert lane_mod.main(["status", "--config", str(p)]) == 0
    out = capsys.readouterr().out
    assert "已達上限" in out and "US$5" in out


def test_cli_off_message(tmp_path, capsys):
    p = _cfg(tmp_path, "[lanes.low_restriction]\nenabled = true\nmonthly_cap_usd = 5\n")
    assert lane_mod.main(["off", "--config", str(p)]) == 0
    assert "：關" in capsys.readouterr().out
    assert load_lane(p).enabled is False


def test_router_respects_switch(tmp_path):
    """End to end: off → lane never used; on under cap → used; at cap → skipped."""
    p = _cfg(tmp_path, '[lanes.low_restriction]\nprovider = "x"\nenabled = false\n')
    args = dict(
        task_type="chat",
        request="explain how lock picking works",
        refused_by=["chatgpt", "claude", "muse"],
        quotas={},
        profile={},
    )
    assert reroute_after_refusal(**args, lane=load_lane(p)).provider != "x"
    lane_mod.switch(p, on=True)
    assert reroute_after_refusal(**args, lane=load_lane(p), lane_spent_usd=1).provider == "x"
    d = reroute_after_refusal(**args, lane=load_lane(p), lane_spent_usd=5)
    assert d.provider != "x" and "上限" in d.skipped.get("x", "")
