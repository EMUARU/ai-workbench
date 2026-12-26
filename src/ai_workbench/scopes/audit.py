"""Check an OpenClaw configuration for ways general conversations could see private memory.

Every rule below is a leak path found in the OpenClaw 2026.12.8 docs or by a real run
(docs/private-general.md lists the evidence). ``error`` means private content can reach
a general conversation or leave the laptop; ``warn`` means a residual risk to accept
knowingly.
"""

from __future__ import annotations

import ntpath
import posixpath
from dataclasses import dataclass

LOCAL_PROVIDERS = ("ollama", "local", "lmstudio", "llamacpp")
LOCAL_EMBEDDINGS = ("ollama", "none", "local")


@dataclass(frozen=True)
class Finding:
    level: str  # "error" | "warn"
    rule: str
    detail: str

    def line(self) -> str:
        return f"[{self.level}] {self.rule}: {self.detail}"


def _is_windows(path: str) -> bool:
    return len(path) > 1 and path[1] == ":" or path.startswith("\\\\")


def resolve(path: str, base: str) -> tuple[str, ...] | None:
    """Absolute, normalized, case-folded path parts; relative paths resolve against ``base``.

    Returns None for paths that cannot be resolved here (``~`` or ``$VAR``), so the
    caller can say so instead of guessing.
    """
    text = str(path).strip()
    if not text or text.startswith("~") or "$" in text or "%" in text:
        return None
    win = _is_windows(text) or _is_windows(base)
    mod = ntpath if win else posixpath
    if not mod.isabs(text):
        if not base:
            return None
        text = mod.join(base, text)
    text = mod.normpath(text)
    if win:
        text = text.replace("\\", "/")
    return tuple(p.lower() for p in text.split("/") if p)


def _inside(child: tuple[str, ...], parent: tuple[str, ...]) -> bool:
    return len(child) >= len(parent) and child[: len(parent)] == parent


def _overlap(a: tuple[str, ...], b: tuple[str, ...]) -> bool:
    return _inside(a, b) or _inside(b, a)


def _get(d: dict | None, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def _extra_paths(section: dict | None) -> list[str]:
    raw = _get(section, "memory", "search", "extraPaths", default=[]) or []
    return [e["path"] if isinstance(e, dict) else str(e) for e in raw]


def _provider(model: str) -> str:
    return str(model).split("/", 1)[0].lower()


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def audit(
    cfg: dict,
    general: str = "main",
    private: str = "private",
    local_only: bool = False,
    keep_days: float | None = None,
) -> list[Finding]:
    """Return findings for an OpenClaw config dict (``openclaw config get`` output).
    ``keep_days``: the secretary's ``private_keep_days``, when it is known."""
    out: list[Finding] = []
    agents = _get(cfg, "agents", "entries", default={}) or {}
    defaults = _get(cfg, "agents", "defaults", default={}) or {}
    if general not in agents or private not in agents:
        missing = [a for a in (general, private) if a not in agents]
        return [Finding("error", "agents", f"agent not configured: {', '.join(missing)}")]
    # Agent entries inherit agents.defaults (workspace, memory, tools, model, sandbox).
    g = _merge(defaults, agents[general])
    p = _merge(defaults, agents[private])

    g_ws, p_ws = g.get("workspace") or "", p.get("workspace") or ""
    g_root, p_root = resolve(g_ws, ""), resolve(p_ws, "")
    if not g_root or not p_root or g_root == p_root:
        out.append(Finding("error", "workspace", "private needs its own absolute workspace"))
        return out
    if _overlap(g_root, p_root):
        out.append(Finding("error", "workspace", "one workspace is inside the other"))

    # Global extraPaths are added to every agent; the general agent's own too.
    for origin, paths in (("global", _extra_paths(cfg)), ("general agent", _extra_paths(g))):
        for path in paths:
            parts = resolve(path, g_ws)
            if parts is None:
                out.append(Finding("warn", "extraPaths", f"{origin} path {path} not checkable"))
            elif _overlap(parts, p_root):
                out.append(
                    Finding("error", "extraPaths", f"{origin} memory path {path} covers private")
                )
    if not any(
        (r := resolve(path, p_ws)) is not None and _inside(r, g_root) for path in _extra_paths(p)
    ):
        out.append(
            Finding("warn", "extraPaths", "private agent does not see general memory (optional)")
        )

    # Conversations are not memory (the owner's rule): transcripts must not be indexed
    # into memory search. OpenClaw only does it when both switches are set (default off).
    global_search = _get(cfg, "memory", "search", default={}) or {}
    for name, entry in ((general, g), (private, p)):
        search = _merge(global_search, _get(entry, "memory", "search", default={}) or {})
        sessions_on = _get(search, "experimental", "sessionMemory", default=False) is True
        if sessions_on and "sessions" in (search.get("sources") or ["memory"]):
            out.append(
                Finding(
                    "error",
                    "transcripts",
                    f"{name} indexes conversation transcripts into memory search; "
                    'conversations are not memory: remove "sessions" from '
                    "memory.search.sources or turn off experimental.sessionMemory",
                )
            )

    # Session tools: cross-agent reads are on by default (visibility "all").
    tools = cfg.get("tools") or {}
    g_tools = _merge(tools, g.get("tools") or {})
    visibility = _get(g_tools, "sessions", "visibility", default="all")
    a2a = _get(g_tools, "agentToAgent", "enabled", default=True)
    if visibility == "all" and a2a is not False:
        out.append(
            Finding(
                "error",
                "sessions",
                "general can read private chats through session tools: set "
                'tools.sessions.visibility = "agent" or tools.agentToAgent.enabled = false',
            )
        )

    # File and command tools of the general agent can open any file on disk.
    if _get(g_tools, "fs", "workspaceOnly", default=False) is not True:
        out.append(
            Finding(
                "error",
                "files",
                "general agent file tools can open the private workspace: "
                "set agents.entries.<general>.tools.fs.workspaceOnly = true",
            )
        )
    if _get(g_tools, "exec", "security", default="") != "deny" and not _get(g, "sandbox", "mode"):
        out.append(
            Finding(
                "warn",
                "commands",
                "general agent can run commands, which can read any file; "
                "accept knowingly or deny exec / use a sandbox",
            )
        )

    # The other direction: the private agent writing into general memory. Its file
    # tools must stay in its own workspace, or a private note can be saved to the
    # general MEMORY.md, where the general agent finds it.
    p_tools = _merge(tools, p.get("tools") or {})
    if _get(p_tools, "fs", "workspaceOnly", default=False) is not True:
        out.append(
            Finding(
                "error",
                "private-writes",
                "private agent file tools can write into general memory: "
                "set agents.entries.<private>.tools.fs.workspaceOnly = true",
            )
        )

    # The facts plugin (docs/facts.md) reads files without the agent's file tools.
    entry = _get(cfg, "plugins", "entries", "facts", default={}) or {}
    listed = _get(entry, "config", "agents", default={}) if entry.get("enabled") else {}
    for name, own in (listed or {}).items():
        reads = [own.get("file", ""), *(own.get("alsoRead") or [])]
        if name != private:
            for path in reads:
                parts = resolve(path, "")
                if parts is None or _overlap(parts, p_root):
                    out.append(Finding("error", "facts", f"{name} reads facts at {path}"))
            if own.get("private"):
                out.append(Finding("error", "facts", f"{name} saves private facts without asking"))
        else:
            parts = resolve(reads[0], "")
            if parts is None or not _inside(parts, p_root):
                out.append(Finding("error", "facts", f"private facts are saved at {reads[0]}"))

    # Private conversations are deleted after a limit (ADR 0008); see private_chats.py.
    if keep_days is not None and not keep_days:
        detail = "private conversations are kept for good: set private_keep_days (secretary.toml)"
        out.append(Finding("warn", "retention", detail))
    kept = _get(cfg, "session", "maintenance", default={}) or {}
    if keep_days and not kept.get("resetArchiveRetention"):
        detail = (
            "OpenClaw keeps a copy of every deleted conversation: "
            'set session.maintenance.resetArchiveRetention, e.g. "10m"'
        )
        out.append(Finding("warn", "retention", detail))
    if keep_days and _get(kept, "coldStorage", "enabled") is not False:
        detail = (
            "OpenClaw packs old conversations into files it never deletes: "
            "set session.maintenance.coldStorage.enabled = false"
        )
        out.append(Finding("warn", "retention", detail))

    if local_only:
        model = p.get("model") or {}
        primary = model if isinstance(model, str) else model.get("primary", "")
        fallbacks = [] if isinstance(model, str) else model.get("fallbacks") or []
        for m in [primary, *fallbacks]:
            if not m or _provider(m) not in LOCAL_PROVIDERS:
                out.append(
                    Finding(
                        "error",
                        "model",
                        f"private agent model {m or '(default)'} is not local: "
                        "private memory would be sent to a provider",
                    )
                )
        emb = _get(p, "memory", "search", "provider") or _get(
            cfg, "memory", "search", "provider", default="auto"
        )
        if str(emb).lower() not in LOCAL_EMBEDDINGS:
            out.append(
                Finding(
                    "error",
                    "embeddings",
                    f"private memory embeddings use {emb!r} (auto = OpenAI): "
                    "set memory.search.provider to ollama",
                )
            )
    return out
