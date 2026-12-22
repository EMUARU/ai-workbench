"""Runs the OpenClaw plugin's own tests, and checks it reads what the router writes (#88)."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from ai_workbench.router import hints

ROOT = Path(__file__).parents[1]
PLUGIN = ROOT / "plugins" / "per-turn-router"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


@needs_node
def test_plugin_unit_tests():
    r = subprocess.run(
        [NODE, "--test", str(ROOT / "tests" / "per_turn_router.test.mjs")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    assert r.returncode == 0, r.stdout + r.stderr


@needs_node
def test_plugin_follows_a_file_the_router_wrote(tmp_path):
    now = datetime.now(UTC)
    ledger, config, out = (tmp_path / n for n in ("q.csv", "router.toml", "hints.json"))
    ledger.write_text(
        "date,provider,window,purpose,used_pct,reset_at,note\n"
        f"{now.isoformat()},chatgpt,weekly,daily,10,{(now + timedelta(days=2)).isoformat()},\n",
        encoding="utf-8",
    )
    config.write_text(
        '[per_turn]\nenabled = true\n[per_turn.models]\nchatgpt = "openai/gpt-x"\n',
        encoding="utf-8",
    )
    hints.refresh(ledger, config, out, now)
    script = f"""
import {{ createRouter }} from {json.dumps((PLUGIN / "route.js").as_uri())};
const r = createRouter({{
  config: {{ hintsFile: {json.dumps(str(out))}, allowedProviders: ["openai"] }},
  readSession: async () => undefined, readHostConfig: () => ({{}}), log() {{}},
}});
console.log(JSON.stringify(await r.resolve({{
  trigger: "user", agentId: "main", sessionKey: "k", modelProviderId: "a", modelId: "b",
}})));
"""
    r = subprocess.run(
        [NODE, "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30
    )
    assert json.loads(r.stdout) == {
        "providerOverride": "openai",
        "modelOverride": "gpt-x",
        "fallbacksOverride": ["a/b"],
    }, r.stderr


def test_manifest_matches_the_package():
    package = json.loads((PLUGIN / "package.json").read_text(encoding="utf-8"))
    manifest = json.loads((PLUGIN / "openclaw.plugin.json").read_text(encoding="utf-8"))
    assert manifest["id"] == package["name"] == "per-turn-router"
    assert "dependencies" not in package
    assert manifest["contracts"] == {"conversationAccess": ["read"]}
