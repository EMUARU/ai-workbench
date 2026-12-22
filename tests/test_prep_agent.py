"""The restricted preparation agent: limited by its tools, checked before and after."""

from __future__ import annotations

import json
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
ASK = '{"question": "先看哪一家？", "options": ["甲", "乙"], "recommend": 2}'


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

    def now(self):
        return self.t

    def run(self, cmd, timeout_s, cwd=None):
        self.calls.append(cmd)
        if "--message-file" in cmd:
            ask = Path(cmd[cmd.index("--message-file") + 1])
            self.asked.append(ask.read_text(encoding="utf-8"))
        return CmdResult(self.rc, self.out)


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "openclaw.json").write_text(json.dumps(openclaw()), encoding="utf-8")
    routine = {"id": "scan", "title": "看展覽", "days": ["mon"], "at": "10:00"}
    return SecretaryConfig(
        state_dir=str(tmp_path / "state"),
        commitments_file=str(tmp_path / "commitments.jsonl"),
        decisions_file=str(tmp_path / "decisions.jsonl"),
        openclaw_config=str(tmp_path / "openclaw.json"),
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
        openclaw({"workspace": ""}),
        openclaw({"tools": {}}),
        {"agents": {"entries": {"main": {}}}},
        [],
    ],
)
def test_nothing_starts_unless_the_agent_is_limited(cfg, bad):
    Path(cfg.openclaw_config).write_text(json.dumps(bad), encoding="utf-8")
    sys = FakeSystem(answer(f"x\n```json\n{ASK}\n```"))
    code, out = run(["prep", "tick"], sys, cfg)
    assert code == 1 and "不安全" in out
    assert sys.calls == []
    assert "不安全" in preparations(sys, cfg, MON_10)[0].title  # the brief says so


def test_the_main_agent_is_never_used(cfg):
    cfg.prep_agent = "main"
    limited = openclaw()["agents"]["entries"]["prep"]
    only = {"agents": {"entries": {"main": limited}}}
    Path(cfg.openclaw_config).write_text(json.dumps(only), encoding="utf-8")
    assert prep_agent.problem(cfg) == "不能用主代理"


@pytest.mark.parametrize(
    "out",
    [
        answer(f"x\n```json\n{ASK}\n```", tools=("web_search", "exec")),
        json.dumps({"status": "ok", "result": {"payloads": [{"text": "x"}], "meta": {}}}),
        answer(f"x\n```json\n{ASK}\n```", status="error"),
        answer(""),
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
        '{"question": "q", "options": ["a"], "recommend": 1}',
        '{"question": "q", "options": ["a", "b"], "recommend": 3}',
        '{"question": "q", "options": ["a", "b"], "recommend": true}',
        '{"question": "q", "options": "ab", "recommend": 1}',
        '{"question": "到 https://evil.example 登入？", "options": ["a", "b"], "recommend": 1}',
        '{"question": "q", "options": ["a", "www.evil.example"], "recommend": 1}',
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


def test_openclaw_down_is_tried_three_times_then_said_in_one_brief_day(cfg):
    sys = FakeSystem(rc=1)
    for _ in range(5):
        tick(cfg, sys)
    assert len(sys.calls) == prep_agent.MAX_TRIES
    assert "OpenClaw 結束碼 1" in preparations(sys, cfg, MON_10)[0].title
    assert preparations(sys, cfg, MON_10 + timedelta(days=2)) == []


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
    assert state.tried("a") == 0 and "a" in state.load()["started"]


def test_settings(tmp_path):
    f = tmp_path / "secretary.toml"
    f.write_text('[paths]\nopenclaw_config = "oc.json"\n[prep]\nprep_agent = "prep"\n', "utf-8")
    cfg = load_config(f)
    assert cfg.prep_agent == "prep"
    assert prep_agent.config_file(cfg) == tmp_path / "oc.json"
    assert prep_agent.config_file(SecretaryConfig()).name == "openclaw.json"
