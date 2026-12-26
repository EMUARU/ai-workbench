"""OpenClaw settings for a general and a private agent (to merge into openclaw.json)."""

from __future__ import annotations

ARCHIVE_KEPT = "10m"


def render(
    general_workspace: str,
    private_workspace: str,
    local_model: str | None = None,
    embedding_model: str = "nomic-embed-text",
    general: str = "main",
    private: str = "private",
) -> dict:
    """Settings that pass ``audit``.

    The general agent keeps its current model and tools; only file containment is added.
    The private agent reads general memory through ``extraPaths`` without being able to
    write it.

    - ``local_model`` given (e.g. ``"ollama/qwen3:8b"``): the private agent runs only on
      that model and embeds with local Ollama, so private content never leaves the laptop
      (passes ``audit(local_only=True)``).
    - ``local_model`` None (default, the owner prefers cloud models): the private agent
      uses the normal models, and memory search is keyword-only (``provider: "none"``),
      so it needs no embedding service (passes ``audit(local_only=False)``).
    """
    sep = "\\" if ":" in general_workspace[:3] else "/"
    gw = general_workspace.rstrip("\\/")
    search: dict = {
        "provider": "none",
        "extraPaths": [f"{gw}{sep}MEMORY.md", f"{gw}{sep}USER.md", f"{gw}{sep}memory"],
    }
    private_entry: dict = {
        "workspace": private_workspace,
        "identity": {"name": "私密"},
        "tools": {"fs": {"workspaceOnly": True}},
        "memory": {"search": search},
    }
    if local_model:
        search |= {"provider": "ollama", "model": embedding_model}
        private_entry["model"] = {"primary": local_model, "fallbacks": []}
    return {
        "agents": {
            # with more than one agent OpenClaw needs to know which one runs system work
            # (found on the laptop, OpenClaw 2026.12.10)
            "defaults": {"systemAgent": {"agentId": general}},
            "entries": {
                general: {
                    "workspace": general_workspace,
                    "identity": {"name": "一般"},
                    "tools": {"fs": {"workspaceOnly": True}},
                    # keyword search: the default embedding search needs an API key the
                    # laptop doesn't have, and silently found nothing there
                    "memory": {"search": {"provider": "none"}},
                },
                private: private_entry,
            },
        },
        # What OpenClaw keeps of a deleted conversation (#154); it has no setting per agent.
        "session": {
            "maintenance": {
                "resetArchiveRetention": ARCHIVE_KEPT,
                "coldStorage": {"enabled": False},
            }
        },
        "tools": {"sessions": {"visibility": "agent"}, "agentToAgent": {"enabled": False}},
    }
