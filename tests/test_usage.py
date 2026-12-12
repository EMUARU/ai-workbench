import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from ai_workbench.doctor.system import CmdResult
from ai_workbench.router import usage
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig
from ai_workbench.secretary.sources import platform

TPE = ZoneInfo("Asia/Taipei")
NOW = datetime(2026, 12, 11, 14, 0, tzinfo=UTC)  # 22:00 Taipei

OPENCLAW = {
    "usage": {
        "providers": [
            {
                "provider": "openai",
                "plan": "plus",
                "windows": [
                    {"label": "5h", "usedPercent": 21, "resetAt": 1797016033000},
                    {"label": "Week", "usedPercent": 62, "resetAt": 1797072132000},
                ],
            }
        ]
    }
}


class FakeSystem:
    def __init__(self, out="", rc=0):
        self.out, self.rc, self.calls = out, rc, []

    def now(self):
        return NOW

    def run(self, cmd, timeout_s):
        self.calls.append(cmd)
        return CmdResult(self.rc, self.out)


def test_openclaw_readings_map_providers_and_windows():
    rows = usage.openclaw_readings(OPENCLAW, NOW)
    assert [(r["provider"], r["window"], r["used_pct"]) for r in rows] == [
        ("chatgpt", "5h", "21"),
        ("chatgpt", "weekly", "62"),
    ]
    assert rows[0]["source"] == "openclaw"


def test_report_uses_latest_reading_and_lists_unknowns(tmp_path):
    q, s = tmp_path / "quota-daily.csv", tmp_path / "spend.csv"
    usage.record_quota(
        q,
        datetime(2026, 12, 11, 0, 0, tzinfo=UTC),
        "claude",
        "weekly",
        22,
        "2026-12-17T07:00+00:00",
        "截圖",
    )
    usage.record_quota(
        q,
        datetime(2026, 12, 11, 13, 0, tzinfo=UTC),
        "claude",
        "weekly",
        48,
        "2026-12-17T07:00+00:00",
        "Claude 用量卡",
    )
    text = usage.report(q, s, NOW, TPE)
    assert "已用 48%" in text and "已用 22%" not in text
    assert "ChatGPT Plus（OpenClaw 主力）：帳本沒有讀數" in text
    assert "Muse：帳本沒有讀數" in text
    assert "本機模型：不計額度" in text


def test_reading_past_its_reset_is_not_shown_as_current(tmp_path):
    q = tmp_path / "quota-daily.csv"
    usage.record_quota(
        q,
        datetime(2026, 12, 11, 0, 0, tzinfo=UTC),
        "claude",
        "5h",
        72,
        "2026-12-11T01:40+00:00",
        "截圖",
    )
    text = usage.report(q, tmp_path / "spend.csv", NOW, TPE)
    assert "已在 12/11 09:40 重置，現在用量不明" in text


def test_spend_counts_latest_credit_reading_once(tmp_path):
    s = tmp_path / "spend.csv"
    usage.record_spend(s, "2026-12", "Claude 額外用量", "credits_used", "25.11", "2026-12-11")
    usage.record_spend(s, "2026-12", "Claude 額外用量", "credits_used", "35.31", "2026-12-11")
    usage.record_spend(s, "2026-12", "Muse", "subscription", "5")
    usage.record_spend(s, "2026-12", "Muse 退款", "refund", "-5")
    usage.record_spend(s, "2026-12", "ChatGPT Plus", "subscription", "")
    usage.record_spend(s, "2026-11", "舊月份", "other", "99")
    total, lines, unknown = usage.spend_summary(usage._rows(s), "2026-12")
    assert round(total, 2) == 35.31
    assert unknown == ["ChatGPT Plus：金額未記帳"]


def test_report_warns_over_budget(tmp_path):
    s = tmp_path / "spend.csv"
    usage.record_spend(s, "2026-12", "Claude 額外用量", "credits_used", "70")
    text = usage.report(tmp_path / "q.csv", s, NOW, TPE)
    assert "已超過常態預算" in text


def test_cli_refresh_appends_openclaw_rows(tmp_path):
    cfg = SecretaryConfig(quota_ledger=str(tmp_path / "quota-daily.csv"), github_enabled=False)
    system = FakeSystem("[plugins] noise\n" + json.dumps(OPENCLAW))
    code, out = run(["usage", "--refresh"], system, cfg)
    assert code == 0
    assert "已從 OpenClaw 讀到 2 筆" in out
    assert "每週：已用 62%，剩 38%" in out
    assert system.calls[0][1:] == ["status", "--usage", "--json"]


def test_cli_refresh_failure_falls_back_to_ledger(tmp_path):
    cfg = SecretaryConfig(quota_ledger=str(tmp_path / "quota-daily.csv"), github_enabled=False)
    code, out = run(["usage", "--refresh"], FakeSystem(rc=-2), cfg)
    assert code == 0 and "讀取失敗" in out


def test_cli_records_quota_and_spend(tmp_path):
    cfg = SecretaryConfig(quota_ledger=str(tmp_path / "quota-daily.csv"), github_enabled=False)
    assert run(["usage", "quota", "claude", "5h", "11"], FakeSystem(), cfg)[0] == 0
    assert run(["usage", "spend", "Muse", "subscription", "5"], FakeSystem(), cfg)[0] == 0
    assert "Muse：US$5.00" in run(["usage"], FakeSystem(), cfg)[1]


def _incident(folder, **kw):
    with (folder / "2026-12.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(kw, ensure_ascii=False) + "\n")


def test_platform_reports_latest_state_per_check(tmp_path):
    _incident(
        tmp_path,
        id="A",
        check="model_auth",
        outcome="escalated",
        started_at="2026-12-11T08:14:51+00:00",
        detail="模型登入失效",
        owner_step="重新登入",
    )
    _incident(
        tmp_path,
        id="B",
        check="model_auth",
        outcome="resolved",
        started_at="2026-12-11T10:27:25+00:00",
        detail="已恢復正常",
    )
    _incident(
        tmp_path,
        id="C",
        check="disk",
        outcome="escalated",
        started_at="2026-12-11T11:00:00+00:00",
        detail="磁碟快滿",
        owner_step="清理",
    )
    items = platform(None, SecretaryConfig(incident_dir=str(tmp_path)), NOW)
    titles = [i.title for i in items]
    assert titles == [
        "[平台] 磁碟快滿（目前仍需要你處理）",
        "[平台] model_auth 目前正常（過去一天出過 2 次狀況，已恢復）",
    ]
    assert items[1].detail == ""


def test_refresh_result_is_kept_for_the_report(tmp_path):
    cfg = SecretaryConfig(
        quota_ledger=str(tmp_path / "quota-daily.csv"),
        state_dir=str(tmp_path / "state"),
        github_enabled=False,
    )
    run(["usage", "--refresh"], FakeSystem(rc=-2), cfg)
    out = run(["usage"], FakeSystem(), cfg)[1]
    assert "上次自動讀 OpenClaw：12/11 22:00 OpenClaw 額度讀取失敗（逾時）" in out


def test_personal_spend_is_shown_but_not_counted(tmp_path):
    s = tmp_path / "spend.csv"
    s.write_text(
        "month,item,kind,amount_usd,charged_on,renewal_date,note\n2026-12,舊列,other,1,,,\n",
        encoding="utf-8",
    )
    usage.record_spend(s, "2026-12", "Muse", "subscription", "5")  # old header: rewritten
    usage.record_spend(
        s,
        "2026-12",
        "Claude API（草個人）",
        "credits_used",
        "35.31",
        "2026-12-11",
        scope="personal",
    )
    usage.record_spend(s, "2026-12", "Claude API（平台）", "other", "2")
    text = usage.report(tmp_path / "q.csv", s, NOW, TPE)
    assert "本月平台花費：已知 US$8.00" in text
    assert "你個人的用量（只顯示，不算進上面的總額）：US$35.31" in text
    assert usage._rows(s)[0]["scope"] == ""  # old rows default to platform


def test_cli_spend_personal_flag(tmp_path):
    cfg = SecretaryConfig(quota_ledger=str(tmp_path / "quota-daily.csv"), github_enabled=False)
    run(["usage", "spend", "Claude API", "other", "10", "--personal"], FakeSystem(), cfg)
    out = run(["usage"], FakeSystem(), cfg)[1]
    assert "本月平台花費：已知 US$0.00" in out and "US$10.00" in out


def test_gaps_name_a_provider_openclaw_skipped():
    # OpenClaw 2026.12.8 leaves Anthropic out when Claude signs in with a setup-token.
    gaps = usage.openclaw_gaps(OPENCLAW)
    assert list(gaps) == ["claude"]
    assert "沒有能讀用量的登入" in gaps["claude"]


def test_gaps_report_openclaw_errors_and_clear_when_read():
    data = json.loads(json.dumps(OPENCLAW))
    data["usage"]["providers"].append(
        {"provider": "anthropic", "windows": [], "error": "HTTP 401: token expired"}
    )
    assert usage.openclaw_gaps(data) == {"claude": "OpenClaw 讀取出錯：HTTP 401: token expired"}
    data["usage"]["providers"][-1] = {
        "provider": "anthropic",
        "windows": [{"label": "Week", "usedPercent": 48}],
    }
    assert usage.openclaw_gaps(data) == {}
    assert ("claude", "weekly", "48") in [
        (r["provider"], r["window"], r["used_pct"]) for r in usage.openclaw_readings(data, NOW)
    ]


def test_refresh_note_names_the_claude_gap(tmp_path):
    cfg = SecretaryConfig(
        quota_ledger=str(tmp_path / "quota-daily.csv"),
        state_dir=str(tmp_path / "state"),
        github_enabled=False,
    )
    run(["usage", "--refresh"], FakeSystem(json.dumps(OPENCLAW)), cfg)
    kept = (tmp_path / "state" / "usage-refresh.txt").read_text(encoding="utf-8")
    assert "已從 OpenClaw 讀到 2 筆即時額度；Claude Pro 讀不到：" in kept


def test_stale_claude_reading_says_how_to_update(tmp_path):
    q, s = tmp_path / "quota-daily.csv", tmp_path / "spend.csv"
    usage.record_quota(
        q,
        datetime(2026, 12, 10, 12, 0, tzinfo=UTC),
        "claude",
        "weekly",
        48,
        "2026-12-17T07:00+00:00",
        "Claude 用量卡",
    )
    text = usage.report(q, s, NOW, TPE)
    assert (
        "現在用量不明；來源 Claude 用量卡（到 claude.ai 設定 → 用量 看，再用 "
        "`secretary usage quota claude weekly <百分比> --reset <重置時間>` 記）"
    ) in text


# Real output of OpenClaw 2026.12.8 (`openclaw status --usage --json`, `usage` part),
# captured 2026-12-12 in a clean install whose only Claude login is a setup-token.
REAL_SETUP_TOKEN_ONLY = '{"usage": {"updatedAt": 1797102140606, "providers": []}}'
# Same install with a claude.ai session key set that does not work.
REAL_WEB_SESSION_FAILED = json.dumps(
    {
        "usage": {
            "providers": [
                {
                    "provider": "anthropic",
                    "displayName": "Claude",
                    "windows": [],
                    "error": "Claude web usage unavailable. Renew the claude.ai session in "
                    "CLAUDE_AI_SESSION_KEY, CLAUDE_WEB_SESSION_KEY or CLAUDE_WEB_COOKIE, "
                    "then retry.",
                    "authProfileId": "anthropic:manual",
                }
            ]
        }
    }
)


def test_real_openclaw_output_with_setup_token_names_the_gap():
    gaps = usage.openclaw_gaps(usage.parse_openclaw(REAL_SETUP_TOKEN_ONLY))
    assert "沒有能讀用量的登入" in gaps["claude"]


def test_real_openclaw_error_is_passed_through():
    gaps = usage.openclaw_gaps(usage.parse_openclaw(REAL_WEB_SESSION_FAILED))
    assert gaps["claude"].startswith("OpenClaw 讀取出錯：Claude web usage unavailable")


def test_window_with_unknown_label_is_still_a_gap():
    data = json.loads(json.dumps(OPENCLAW))
    data["usage"]["providers"].append(
        {"provider": "anthropic", "windows": [{"label": "Opus", "usedPercent": 30}]}
    )
    assert usage.openclaw_readings(data, NOW)[-1]["provider"] == "chatgpt"
    assert "沒有 5 小時或每週" in usage.openclaw_gaps(data)["claude"]


def test_multiline_error_is_flattened_and_cut():
    data = {
        "usage": {"providers": [{"provider": "anthropic", "error": "HTTP 500\n<html>" + "x" * 400}]}
    }
    why = usage.openclaw_gaps(data, ("claude",))["claude"]
    assert "\n" not in why and why.endswith("…") and len(why) < 200


def test_parse_skips_log_lines_with_braces_before_and_after():
    text = "[warn] plugin {x} slow\n" + json.dumps(OPENCLAW) + "\n[info] done {ok}\n"
    assert usage.parse_openclaw(text) == OPENCLAW
    with pytest.raises(ValueError):
        usage.parse_openclaw("[warn] nothing {here}")


def test_unreadable_output_is_a_failure_note_not_a_crash(tmp_path):
    cfg = SecretaryConfig(
        quota_ledger=str(tmp_path / "quota-daily.csv"),
        state_dir=str(tmp_path / "state"),
        github_enabled=False,
    )
    run(["usage", "--refresh"], FakeSystem("[warn] plugin {x} slow"), cfg)
    kept = (tmp_path / "state" / "usage-refresh.txt").read_text(encoding="utf-8")
    assert "讀取失敗（輸出看不懂）" in kept


def test_live_providers_setting_silences_a_chosen_manual_provider(tmp_path):
    cfg = SecretaryConfig(
        quota_ledger=str(tmp_path / "quota-daily.csv"),
        state_dir=str(tmp_path / "state"),
        github_enabled=False,
        usage_live_providers=["chatgpt"],
    )
    run(["usage", "--refresh"], FakeSystem(json.dumps(OPENCLAW)), cfg)
    kept = (tmp_path / "state" / "usage-refresh.txt").read_text(encoding="utf-8")
    assert "讀不到" not in kept
