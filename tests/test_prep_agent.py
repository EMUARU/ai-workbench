"""The restricted preparation agent: limited by its tools, checked before and after."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_workbench.doctor.system import CmdResult
from ai_workbench.secretary import prep, prep_agent
from ai_workbench.secretary.cli import run
from ai_workbench.secretary.config import SecretaryConfig, load_config
from ai_workbench.secretary.sources import decisions, preparations

MON_10 = datetime(2026, 12, 21, 2, 0, tzinfo=UTC)  # Monday 10:00 Taipei
KEY = "routine:scan:2026-12-21"
ASK = '{"question": "先看哪一家？10:30 出發", "options": ["甲", "乙"], "recommend": 2}'


def openclaw(agent: dict | None = None, **tools) -> dict:
    entry = {
        "workspace": "D:/w/prep",
        "skills": [],
        "tools": {"allow": ["web_search", "web_fetch"], **tools},
    }
    return {
        "agents": {
            "defaults": {"systemAgent": {"agentId": "main"}, "workspace": "D:/w/main"},
            "entries": {"main": {"workspace": "D:/w/main"}, "prep": entry | (agent or {})},
        }
    }


def answer(text: str, tools=("web_search", "web_fetch"), status="ok") -> str:
    report = {"tools": {"entries": [{"name": t} for t in tools]}}
    result = {"payloads": [{"text": text}], "meta": {"systemPromptReport": report}}
    return "a warning line\n" + json.dumps({"status": status, "result": result})


class FakeSystem:
    def __init__(self, out="", rc=0):
        self.t, self.out, self.rc, self.calls, self.asked = MON_10, out, rc, [], []
        self.up = True

    def now(self):
        return self.t

    def run(self, cmd, timeout_s, cwd=None):
        if cmd[1:] == ["health"]:
            return CmdResult(0 if self.up else 1)
        self.calls.append(cmd)
        if "--message-file" in cmd:
            ask = Path(cmd[cmd.index("--message-file") + 1])
            self.asked.append(ask.read_text(encoding="utf-8"))
        return CmdResult(self.rc, self.out)


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    home = tmp_path / ".openclaw"
    home.mkdir()
    monkeypatch.setattr(prep_agent, "config_file", lambda: home / "openclaw.json")
    for key in prep_agent.MOVED:
        monkeypatch.delenv(key, raising=False)
    for name in ("openclaw.json", "openclaw.json.last-good"):
        (home / name).write_text(json.dumps(openclaw()), encoding="utf-8")
    routine = {"id": "scan", "title": "看展覽", "days": ["mon"], "at": "10:00"}
    return SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "commitments.jsonl"),
        decisions_file=str(tmp_path / "decisions.jsonl"),
        prep_enabled=True,
        prep_agent="prep",
        prep_routines=[routine],
    )


def tick(cfg, system):
    code, out = run(["prep", "tick"], system, cfg)
    assert code == 0, out
    return json.loads(out)


def test_a_job_ends_in_a_draft_and_a_marked_decision(cfg):
    sys = FakeSystem(answer(f"## 兩家展覽\n\n內容\n\n```json\n{ASK}\n```\n"))
    assert tick(cfg, sys)["started"] == [KEY]
    cmd = sys.calls[0]
    assert cmd[1:4] == ["agent", "--agent", "prep"]
    assert cmd[cmd.index("--session-key") + 1].startswith("agent:prep:")
    assert "「看展覽」" in sys.asked[0]
    draft = prep_agent.draft_path(cfg, KEY)
    text = draft.read_text(encoding="utf-8")
    assert "兩家展覽" in text and "外部內容" in text and "```json" not in text
    assert [f.name for f in draft.parent.iterdir()] == [draft.name]  # nothing left behind
    (item,) = decisions(sys, cfg, MON_10)
    assert item.untrusted
    for part in ("先看哪一家", "1. 甲", "2. 乙", "推薦：乙", str(draft)):
        assert part in item.title
    assert preparations(sys, cfg, MON_10 + timedelta(hours=9)) == []
    tick(cfg, sys)
    assert len(sys.calls) == 1  # once


def test_done_needs_no_decision(cfg):
    sys = FakeSystem(answer('草稿\n```json\n{"done": true}\n```'))
    assert tick(cfg, sys)["started"] == [KEY]
    assert decisions(sys, cfg, MON_10) == []
    assert prep_agent.draft_path(cfg, KEY).exists()


@pytest.mark.parametrize(
    "bad",
    [
        openclaw(allow=["web_search", "exec"]),
        openclaw(allow=["*"]),
        openclaw(allow=["group:web"]),
        openclaw(allow=[]),
        openclaw(alsoAllow=["exec"]),
        openclaw(byProvider={"openai": {"allow": ["exec"]}}),
        openclaw({"skills": ["github"]}),
        openclaw({"skills": None}),
        openclaw({"workspace": "D:/w/main"}),
        openclaw(
            {"workspace": "d:\\W\\MAIN"} if sys.platform == "win32" else {"workspace": "D:/w//main"}
        ),
        openclaw({"workspace": "~/.openclaw/workspace"}),
        openclaw({"workspace": ""}),
        openclaw({"tools": {}}),
        {"agents": {"entries": {"main": {}}}},
        [],
    ],
)
def test_nothing_starts_unless_the_agent_is_limited(cfg, bad):
    prep_agent.config_file().write_text(json.dumps(bad), encoding="utf-8")
    sys = FakeSystem(answer(f"x\n```json\n{ASK}\n```"))
    code, out = run(["prep", "tick"], sys, cfg)
    assert code == 1 and "不安全" in out
    assert sys.calls == []
    assert "不安全" in preparations(sys, cfg, MON_10)[0].title  # the brief says so


def test_the_main_agent_is_never_used(cfg):
    cfg.prep_agent = "main"
    limited = openclaw()["agents"]["entries"]["prep"]
    only = {"agents": {"entries": {"main": limited}}}
    prep_agent.config_file().write_text(json.dumps(only), encoding="utf-8")
    assert prep_agent.problem(cfg) == "不能用主代理"


@pytest.mark.parametrize(
    "out",
    [
        answer(f"x\n```json\n{ASK}\n```", tools=("web_search", "exec")),
        json.dumps({"status": "ok", "result": {"payloads": [{"text": "x"}], "meta": {}}}),
        answer(f"x\n```json\n{ASK}\n```", status="error"),
        answer(""),
        answer('```json\n{"done": true}\n```'),
        "not json",
    ],
)
def test_a_reply_that_cannot_be_trusted_makes_no_decision(cfg, out):
    sys = FakeSystem(out)
    assert tick(cfg, sys)["failed"] == [KEY]
    assert decisions(sys, cfg, MON_10) == []
    assert not prep_agent.draft_path(cfg, KEY).exists()
    assert "準備沒有完成" in preparations(sys, cfg, MON_10)[0].title
    tick(cfg, sys)
    assert len(sys.calls) == 1


@pytest.mark.parametrize(
    "block",
    [
        "{}",
        "not json",
        '{"done": 1}',
        '{"question": "q", "options": ["a"], "recommend": 1}',
        '{"question": "q", "options": ["a", "b"], "recommend": 3}',
        '{"question": "q", "options": ["a", "b"], "recommend": true}',
        '{"question": "q", "options": "ab", "recommend": 1}',
        '{"question": "到 https://evil.example 登入？", "options": ["a", "b"], "recommend": 1}',
        '{"question": "q", "options": ["a", "www.evil.example"], "recommend": 1}',
        '{"question": "q", "options": ["a", "evil.example/login"], "recommend": 1}',
        '{"question": "q", "options": ["a", "[b](file:///C:/x)"], "recommend": 1}',
        '{"question": "寄到 mailto:x@y", "options": ["a", "b"], "recommend": 1}',
        json.dumps({"question": "q" * 201, "options": ["a", "b"], "recommend": 1}),
        "[]",
    ],
)
def test_a_draft_without_a_usable_decision_is_kept_and_named(cfg, block):
    sys = FakeSystem(answer(f"草稿內容\n```json\n{block}\n```"))
    assert tick(cfg, sys)["failed"] == [KEY]
    assert "草稿內容" in prep_agent.draft_path(cfg, KEY).read_text(encoding="utf-8")
    assert decisions(sys, cfg, MON_10) == []
    assert "草稿在" in preparations(sys, cfg, MON_10)[0].title


def test_openclaw_down_waits_and_a_failed_run_is_not_repeated(cfg):
    sys_ = FakeSystem(rc=1)
    sys_.up = False
    assert run(["prep", "tick"], sys_, cfg)[0] == 1
    assert sys_.calls == [] and prep.PrepState(cfg).load()["started"] == {}
    sys_.up = True
    for _ in range(3):
        tick(cfg, sys_)
    assert len(sys_.calls) == 1  # the Gateway may still be working on it
    assert "OpenClaw 結束碼 1" in preparations(sys_, cfg, MON_10)[0].title
    assert preparations(sys_, cfg, MON_10 + timedelta(days=2)) == []


def test_settings_the_gateway_still_uses_count_too(cfg):
    good = prep_agent.config_file()
    used = good.with_name("openclaw.json.last-good")
    used.write_text(json.dumps(openclaw(allow=["exec"])), encoding="utf-8")
    assert "Gateway" in prep_agent.problem(cfg)
    used.unlink()
    assert prep_agent.problem(cfg)


def test_the_check_is_repeated_before_the_next_job(cfg):
    cfg.prep_routines.append(cfg.prep_routines[0] | {"id": "two"})
    sys_ = FakeSystem(answer('x\n```json\n{"done": true}\n```'))
    real = sys_.run

    def loosen(cmd, timeout_s, cwd=None):
        res = real(cmd, timeout_s)
        if "--message-file" in cmd:
            prep_agent.config_file().write_text(json.dumps(openclaw(allow=["exec"])), "utf-8")
        return res

    sys_.run = loosen
    assert run(["prep", "tick"], sys_, cfg)[0] == 1
    assert len(sys_.calls) == 1


def test_an_earlier_failure_is_still_shown_when_the_settings_are_unsafe(cfg):
    tick(cfg, FakeSystem("not json"))
    prep_agent.config_file().unlink()
    titles = [i.title for i in preparations(None, cfg, MON_10)]
    assert len(titles) == 2 and "不安全" in titles[0] and "沒有完成" in titles[1]


def test_a_crash_in_one_job_is_named_and_the_next_still_runs(cfg, monkeypatch):
    cfg.prep_routines.append(cfg.prep_routines[0] | {"id": "two"})
    real = prep_agent.read_reply
    calls = []

    def once_broken(out):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError
        return real(out)

    monkeypatch.setattr(prep_agent, "read_reply", once_broken)
    out = tick(cfg, FakeSystem(answer('x\n```json\n{"done": true}\n```')))
    assert out["failed"] == [KEY] and out["started"] == ["routine:two:2026-12-21"]


def test_the_records_of_an_old_state_file_still_load(cfg):
    path = Path(cfg.state_dir) / "prep.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"started": {"a": "2026-12-21T00:00:00+00:00"}, "done": {}}', "utf-8")
    state = prep.PrepState(cfg)
    assert "a" in state.load()["started"] and state.load()["failed"] == {}


def test_settings(tmp_path):
    f = tmp_path / "secretary.toml"
    f.write_text('[prep]\nprep_agent = "prep"\n', "utf-8")
    assert load_config(f).prep_agent == "prep"
    assert prep_agent.config_file() == Path.home() / ".openclaw" / "openclaw.json"


def test_an_openclaw_pointed_elsewhere_is_refused(cfg, monkeypatch):
    assert prep_agent.problem(cfg) == ""
    monkeypatch.setenv("OPENCLAW_CONFIG_PATH", "D:/other.json")
    assert "OPENCLAW_CONFIG_PATH" in prep_agent.problem(cfg)


def test_the_usual_places_named_out_loud_are_not_elsewhere(cfg, monkeypatch, tmp_path):
    """The Gateway sets OPENCLAW_STATE_DIR itself, so a job it starts has it."""
    monkeypatch.setenv("OPENCLAW_STATE_DIR", str(tmp_path / "x" / ".." / ".openclaw"))
    assert prep_agent.problem(cfg) == ""
    monkeypatch.setenv("OPENCLAW_CONFIG_PATH", str(tmp_path / ".openclaw" / "openclaw.json"))
    assert prep_agent.problem(cfg) == ""
    monkeypatch.setenv("OPENCLAW_STATE_DIR", str(tmp_path / "other"))
    assert "OPENCLAW_STATE_DIR" in prep_agent.problem(cfg)


@pytest.mark.parametrize("key", ["OPENCLAW_HOME", "OPENCLAW_PROFILE"])
def test_another_home_or_profile_is_always_refused(cfg, monkeypatch, tmp_path, key):
    monkeypatch.setenv(key, str(tmp_path / ".openclaw"))
    assert key in prep_agent.problem(cfg)


@pytest.mark.parametrize(
    "bad",
    ["惡意.公司", "example。com", "a．b", "10.0.0.1/x", "甲\u202e乙", "甲\u200b乙", "甲\u2028乙"],
)
def test_hidden_marks_and_other_domains_are_refused(bad):
    assert not prep_agent._plain(bad)


@pytest.mark.parametrize("good", ["10:30 出發。先看甲", "票價 1.5 倍", "甲（推薦）／乙？"])
def test_ordinary_sentences_pass(good):
    assert prep_agent._plain(good)


def test_a_json_example_inside_the_draft_is_kept():
    draft, end = prep_agent.split(f"前\n```json\n{{}}\n```\n後\n```json\n{ASK}\n```")
    assert end["recommend"] == 2 and draft.endswith("後") and "```json" in draft
