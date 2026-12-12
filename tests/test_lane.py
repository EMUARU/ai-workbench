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


# --- edge cases found by the independent review ---


@pytest.mark.parametrize(
    "header",
    [
        "[lanes.low_restriction]  # paid lane",
        "[ lanes.low_restriction ]",
        '["lanes".low_restriction]',
    ],
)
def test_header_spellings_are_found(tmp_path, header):
    p = _cfg(tmp_path, f"{header}\nenabled = false\nmonthly_cap_usd = 2\n")
    assert lane_mod.switch(p, on=True) == Lane(provider="", enabled=True, monthly_cap_usd=2)
    assert p.read_text(encoding="utf-8").count("low_restriction") == 1


@pytest.mark.parametrize(
    "text",
    [
        '[lanes]\nlow_restriction = {provider = "p", enabled = false}\n',
        "[lanes]\nlow_restriction.enabled = false\n",
        '[lanes.low_restriction]\nfoo = [\n["a"],\n]\nenabled = false\n',
        '[lanes.low_restriction]\n"enabled" = false\n',
        '[lanes.low_restriction]\nnote = """\nenabled = false\n"""\n',
    ],
)
def test_layouts_it_cannot_edit_leave_file_untouched(tmp_path, text):
    p = _cfg(tmp_path, text)
    with pytest.raises(ValueError):
        lane_mod.switch(p, on=True)
    assert p.read_text(encoding="utf-8") == text


def test_broken_file_is_not_touched(tmp_path):
    p = _cfg(tmp_path, "[lanes.low_restriction\nenabled = false\n")
    with pytest.raises(ValueError):
        lane_mod.switch(p, on=True)
    assert p.read_text(encoding="utf-8") == "[lanes.low_restriction\nenabled = false\n"


def test_bom_file_works_and_keeps_bom(tmp_path, capsys):
    p = tmp_path / "router.toml"
    p.write_bytes(b"\xef\xbb\xbf[lanes.low_restriction]\nenabled = false\n")
    assert lane_mod.main(["status", "--config", str(p)]) == 0
    assert lane_mod.switch(p, on=True).enabled
    assert p.read_bytes().startswith(b"\xef\xbb\xbf")
    assert load_lane(p).enabled


def test_hash_inside_quoted_value_is_not_a_comment(tmp_path):
    p = _cfg(tmp_path, '[lanes.low_restriction]\nprovider = "a#b"  # note\nenabled = false\n')
    lane_mod.switch(p, on=True, provider="x")
    assert 'provider = "x"  # note' in p.read_text(encoding="utf-8")


@pytest.mark.parametrize("cap", [float("inf"), float("-inf")])
def test_infinite_cap_rejected(tmp_path, cap):
    p = _cfg(tmp_path, "[lanes.low_restriction]\nenabled = false\n")
    with pytest.raises(ValueError):
        lane_mod.switch(p, on=True, cap=cap)


def test_large_cap_written_exactly(tmp_path):
    p = _cfg(tmp_path, "")
    assert lane_mod.switch(p, on=True, cap=1234567).monthly_cap_usd == 1234567


@pytest.mark.parametrize("provider", ["OpenAI", "claude", "meta", "bad\x01name", "a b"])
def test_bad_or_subscription_provider_rejected(tmp_path, provider):
    p = _cfg(tmp_path, "[lanes.low_restriction]\nenabled = false\n")
    with pytest.raises(ValueError):
        lane_mod.switch(p, on=True, provider=provider)


@pytest.mark.parametrize(
    ("line", "enabled", "provider", "cap"),
    [
        ('enabled = "false"', False, "", 0.0),
        ('enabled = true\nprovider = "chatgpt"', True, "", 0.0),
        ("enabled = true\nmonthly_cap_usd = inf", True, "", 0.0),
        ("enabled = true\nmonthly_cap_usd = -3", True, "", 0.0),
    ],
)
def test_doubtful_values_read_as_off_or_capped(line, enabled, provider, cap):
    from ai_workbench.router.dispatch import lane_from_text

    got = lane_from_text(f"[lanes.low_restriction]\n{line}\n")
    assert (got.enabled, got.provider, got.monthly_cap_usd) == (enabled, provider, cap)


def test_personal_lane_spend_not_counted(tmp_path):
    from ai_workbench.router.__main__ import lane_spent

    spend = tmp_path / "spend.csv"
    spend.write_text(
        "month,item,kind,amount_usd,scope\n"
        "2026-12,x,lane,4,personal\n2026-12,x,lane,1,platform\n2026-12,x,lane,0.5,\n",
        encoding="utf-8",
    )
    assert lane_spent(spend, "2026-12", "x") == 1.5


def test_default_spend_path_independent_of_cwd(tmp_path, monkeypatch):
    p = _cfg(tmp_path, "")
    monkeypatch.chdir(p.parent)
    assert lane_mod.default_spend(Path("router.toml")) == tmp_path / "ledger" / "spend.csv"
