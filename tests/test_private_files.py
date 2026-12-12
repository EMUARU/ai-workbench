import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("cpf", ROOT / "scripts/check_private_files.py")
cpf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cpf)


def test_repo_has_no_personal_data():
    assert cpf.check() == []


def test_openclaw_memory_and_ledgers_are_flagged(tmp_path):
    files = [
        "USER.md",
        "workspace/MEMORY.md",
        "openclaw-workspace/AGENTS.md",
        "notes/memory/2026-12-12.md",
        "ledger/quota-daily.csv",
        "x/state.sqlite",
        "docs/architecture.md",
        "skills/team-mode/SKILL.md",
    ]
    flagged = {line.split(":")[0] for line in cpf.check(tmp_path, files)}
    assert flagged == set(files[:6])


def test_addresses_and_topics_in_contents_are_flagged(tmp_path):
    (tmp_path / "a.toml").write_text('ntfy_topic = "my-secret-topic"\n', encoding="utf-8")
    address = "laptop-x.tail" + "1234ab.ts.net"  # split: this file is scanned too
    (tmp_path / "b.md").write_text(f"open https://{address}/\n", encoding="utf-8")
    (tmp_path / "c.toml").write_text('ntfy_topic = ""   # filled in privately\n', encoding="utf-8")
    problems = cpf.check(tmp_path, ["a.toml", "b.md", "c.toml"])
    assert problems == ["a.toml: ntfy-topic", "b.md: tailscale-address"]
