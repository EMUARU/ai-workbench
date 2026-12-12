import json
from datetime import date

import pytest

from ai_workbench.scopes.__main__ import main
from ai_workbench.scopes.audit import audit
from ai_workbench.scopes.notes import move, scan
from ai_workbench.scopes.render import render
from ai_workbench.scopes.sensitive import classify

GW, PW = r"D:\AI_Workbench\openclaw-workspace", r"D:\AI_Workbench\openclaw-private"


def rules(findings, level="error"):
    return sorted({f.rule for f in findings if f.level == level})


def test_rendered_settings_pass_the_audit():
    cloud = render(GW, PW)
    assert rules(audit(cloud)) == []
    assert cloud["agents"]["entries"]["private"]["memory"]["search"]["provider"] == "none"
    assert "model" not in cloud["agents"]["entries"]["private"]  # uses the normal models
    local = render(GW, PW, local_model="ollama/qwen3:8b")
    assert rules(audit(local, local_only=True)) == []


def test_private_reads_general_memory_but_not_the_reverse():
    cfg = render(GW, PW)
    private_paths = cfg["agents"]["entries"]["private"]["memory"]["search"]["extraPaths"]
    assert all(p.startswith(GW) for p in private_paths)
    assert "memory" not in cfg["agents"]["entries"]["main"]


@pytest.mark.parametrize(
    ("break_it", "rule"),
    [
        # general agent indexes the private workspace
        (
            lambda c: c["agents"]["entries"]["main"].update(
                {"memory": {"search": {"extraPaths": [PW + r"\memory"]}}}
            ),
            "extraPaths",
        ),
        # a global extra path is added to every agent, general included
        (lambda c: c.update({"memory": {"search": {"extraPaths": [PW.lower()]}}}), "extraPaths"),
        # same workspace, or one nested in the other
        (lambda c: c["agents"]["entries"]["private"].update({"workspace": GW}), "workspace"),
        (
            lambda c: c["agents"]["entries"]["private"].update({"workspace": GW + r"\private"}),
            "workspace",
        ),
        # OpenClaw default: session tools can read other agents' chats
        (lambda c: c.pop("tools"), "sessions"),
        # file tools reach outside the workspace
        (lambda c: c["agents"]["entries"]["main"].pop("tools"), "files"),
    ],
)
def test_each_leak_path_is_an_error(break_it, rule):
    cfg = render(GW, PW)
    break_it(cfg)
    assert rule in rules(audit(cfg))


def test_local_only_rejects_cloud_model_and_default_embeddings():
    cfg = render(GW, PW, local_model="ollama/qwen3:8b")
    cfg["agents"]["entries"]["private"]["model"]["fallbacks"] = ["openai/gpt-5.5"]
    cfg["agents"]["entries"]["private"]["memory"]["search"].pop("provider")  # auto = OpenAI
    assert rules(audit(cfg, local_only=True)) == ["embeddings", "model"]
    # cloud settings checked as local-only: the model is not local, keyword search is fine
    assert rules(audit(render(GW, PW), local_only=True)) == ["model"]


def test_missing_agent_and_exec_warning():
    assert rules(audit({"agents": {"entries": {"main": {}}}})) == ["agents"]
    assert rules(audit(render(GW, PW)), "warn") == ["commands"]
    cfg = render(GW, PW)
    cfg["agents"]["entries"]["main"]["tools"]["exec"] = {"security": "deny"}
    assert rules(audit(cfg), "warn") == []


@pytest.mark.parametrize(
    ("text", "cats"),
    [
        ("下週二要去看診，醫生說要換藥", {"health"}),
        ("最近跟女友吵架，可能會分手", {"relationships"}),
        ("信用卡債還剩 20 萬", {"money"}),
        ("身分證 A123456789", {"identity"}),
        ("my password is hunter2", {"sign_in"}),
        ("喜歡用 Python 寫測試", set()),
        ("router 專案下週要合併", set()),
    ],
)
def test_sensitive_classifier(text, cats):
    assert classify(text) == cats


def test_scan_and_move_a_sensitive_note(tmp_path):
    gw, pw = tmp_path / "general", tmp_path / "private"
    (gw / "memory").mkdir(parents=True)
    (gw / "MEMORY.md").write_text(
        "- 喜歡繁體中文回覆\n- 每週三固定看診（精神科）\n", encoding="utf-8"
    )
    (gw / "memory" / "2026-12-12.md").write_text("- 討論 router\n", encoding="utf-8")
    notes = scan(gw)
    assert [(n.file.name, n.line_no, set(n.categories)) for n in notes] == [
        ("MEMORY.md", 2, {"health"})
    ]
    target = move(notes[0].file, notes[0].line_no, pw, date(2026, 12, 13))
    assert target.read_text(encoding="utf-8") == "- 每週三固定看診（精神科）\n"
    assert (gw / "MEMORY.md").read_text(encoding="utf-8") == "- 喜歡繁體中文回覆\n"
    assert scan(gw) == []
    with pytest.raises(ValueError):
        move(gw / "MEMORY.md", 9, pw, date(2026, 12, 13))


def test_cli_render_audit_scan(tmp_path, capsys):
    assert main(["render", GW, PW]) == 0
    cfg_file = tmp_path / "cfg.json"
    cfg_file.write_text(capsys.readouterr().out, encoding="utf-8")
    assert main(["audit", "--from-json", str(cfg_file)]) == 0
    broken = json.loads(cfg_file.read_text(encoding="utf-8"))
    broken.pop("tools")
    cfg_file.write_text(json.dumps(broken), encoding="utf-8")
    assert main(["audit", "--from-json", str(cfg_file)]) == 1
    assert "[error] sessions" in capsys.readouterr().out
    (tmp_path / "MEMORY.md").write_text("- 欠債 5 萬\n", encoding="utf-8")
    assert main(["scan", str(tmp_path)]) == 1
    assert "（金錢）" in capsys.readouterr().out
