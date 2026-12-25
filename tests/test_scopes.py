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
    general_search = cfg["agents"]["entries"]["main"]["memory"]["search"]
    assert general_search == {"provider": "none"}  # keyword only, no extra paths
    assert cfg["agents"]["defaults"]["systemAgent"]["agentId"] == "main"


def test_scan_survives_non_utf8_notes(tmp_path):
    from ai_workbench.scopes.notes import scan

    (tmp_path / "MEMORY.md").write_bytes("電話 0912-345-678\n".encode() + b"\xff\xfe bad\n")
    assert scan(tmp_path)  # no UnicodeDecodeError, the phone line is still found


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
        # a parent folder of the private workspace, or a relative path into it
        (
            lambda c: c.update({"memory": {"search": {"extraPaths": [r"D:\AI_Workbench"]}}}),
            "extraPaths",
        ),
        (
            lambda c: c["agents"]["entries"]["main"].update(
                {"memory": {"search": {"extraPaths": [r"..\openclaw-private\memory"]}}}
            ),
            "extraPaths",
        ),
        # agents.defaults apply to every agent
        (
            lambda c: c["agents"].update(
                {"defaults": {"memory": {"search": {"extraPaths": [PW]}}}}
            ),
            "extraPaths",
        ),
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
        ("我的是A123456789", {"identity"}),  # no space: CJK next to the ID
        ("手機0912345678", {"identity"}),
        ("跑 diagnostics 看 router", set()),
        ("tokenizer 換版本、token budget 調高", set()),
        ("程式卡住在第 3 步", set()),
        ("my password is hunter2", {"sign_in"}),
        ("喜歡用 Python 寫測試", set()),
        ("router 專案下週要合併", set()),
    ],
)
def test_sensitive_classifier(text, cats):
    assert classify(text) == cats


def test_scan_and_move_sensitive_notes(tmp_path):
    gw, pw = tmp_path / "general", tmp_path / "private"
    (gw / "memory" / "2026").mkdir(parents=True)
    (gw / "MEMORY.md").write_text(
        "- 喜歡繁體中文回覆\n- 每週三固定看診（精神科）\n- 用 VS Code\n- 信用卡債還剩 20 萬\n",
        encoding="utf-8",
    )
    (gw / "memory" / "2026" / "12-12.md").write_text("- 醫生說要換藥\n", encoding="utf-8")
    notes = scan(gw)
    assert [(n.file.name, n.line_no) for n in notes] == [
        ("MEMORY.md", 2),
        ("MEMORY.md", 4),
        ("12-12.md", 1),
    ]  # subfolders too
    # Both lines move in one call; numbering from the scan stays valid.
    expected = {n.line_no: n.text for n in notes[:2]}
    target = move(gw / "MEMORY.md", [4, 2], pw, date(2026, 12, 13), expected)
    assert (
        target.read_text(encoding="utf-8") == "- 每週三固定看診（精神科）\n- 信用卡債還剩 20 萬\n"
    )
    assert (gw / "MEMORY.md").read_text(encoding="utf-8") == "- 喜歡繁體中文回覆\n- 用 VS Code\n"
    with pytest.raises(ValueError):
        move(gw / "MEMORY.md", [9], pw, date(2026, 12, 13))
    with pytest.raises(ValueError, match="changed since the scan"):
        move(gw / "MEMORY.md", [1], pw, date(2026, 12, 13), {1: "- 別的內容"})
    assert not list(gw.glob(".*.tmp"))  # atomic replace leaves no temp files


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
    (tmp_path / "MEMORY.md").write_text("- 欠債 5 萬\n- 用 VS Code\n", encoding="utf-8")
    assert main(["scan", str(tmp_path)]) == 1
    assert "（金錢）" in capsys.readouterr().out
    pw = str(tmp_path / "private")
    assert main(["move", str(tmp_path / "MEMORY.md"), "2", "--to", pw]) == 1  # not private
    assert main(["move", str(tmp_path / "MEMORY.md"), "1", "--to", pw]) == 0
    assert main(["audit", "--openclaw", str(tmp_path / "no-such-openclaw")]) == 1
    assert "[error] config" in capsys.readouterr().out


def test_defaults_count_for_both_agents():
    cfg = render(GW, PW, local_model="ollama/qwen3:8b")
    del cfg["agents"]["entries"]["private"]["model"]
    cfg["agents"]["defaults"] = {"model": {"primary": "ollama/qwen3:8b"}}
    assert rules(audit(cfg, local_only=True)) == []
    cfg = render(GW, PW)
    del cfg["agents"]["entries"]["main"]["tools"]
    cfg["agents"]["defaults"] = {"tools": {"fs": {"workspaceOnly": True}}}
    assert "files" not in rules(audit(cfg))


def test_unresolvable_paths_are_named():
    cfg = render(GW, PW)
    cfg["memory"] = {"search": {"extraPaths": ["~/notes"]}}
    assert any("not checkable" in f.detail for f in audit(cfg))


@pytest.mark.parametrize("where", ["global", "main", "private"])
def test_transcripts_indexed_into_memory_is_an_error(where):
    # the owner's rule: memory is memory, conversations are not memory
    cfg = render(GW, PW)
    on = {"search": {"sources": ["memory", "sessions"], "experimental": {"sessionMemory": True}}}
    if where == "global":
        cfg["memory"] = on
    else:
        cfg["agents"]["entries"][where].setdefault("memory", {}).setdefault("search", {}).update(
            on["search"]
        )
    assert "transcripts" in rules(audit(cfg))


def test_sessions_source_alone_does_not_index_transcripts():
    # OpenClaw needs experimental.sessionMemory too (reference/memory-config.md)
    cfg = render(GW, PW)
    cfg["memory"] = {"search": {"sources": ["memory", "sessions"]}}
    assert "transcripts" not in rules(audit(cfg))


@pytest.mark.parametrize(
    ("agents", "want"),
    [
        ({"main": {"file": GW + r"\memory\facts.md"}}, []),
        (
            {
                "main": {"file": GW + r"\memory\facts.md"},
                "private": {
                    "file": PW + r"\memory\facts.md",
                    "alsoRead": [GW + r"\memory\facts.md"],
                    "private": True,
                },
            },
            [],
        ),
        ({"main": {"file": PW + r"\memory\facts.md"}}, ["facts"]),
        ({"main": {"file": GW + r"\f.md", "alsoRead": [PW + r"\memory\facts.md"]}}, ["facts"]),
        ({"prep": {"file": PW + r"\memory\facts.md"}}, ["facts"]),
        ({"main": {"file": GW + r"\f.md", "private": True}}, ["facts"]),
        ({"main": {"file": "facts.md"}}, ["facts"]),
        ({"private": {"file": GW + r"\memory\facts.md"}}, ["facts"]),
    ],
)
def test_facts_plugin_paths_keep_private_apart(agents, want):
    cfg = render(GW, PW)
    entry = {"enabled": True, "config": {"agents": agents}}
    cfg["plugins"] = {"entries": {"facts": entry}}
    assert rules(audit(cfg)) == want
    entry["enabled"] = False
    assert rules(audit(cfg)) == []
