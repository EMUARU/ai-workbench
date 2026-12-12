"""Check an OpenClaw configuration for ways general conversations could see private memory.

Every rule below is a leak path found in the OpenClaw 2026.12.8 docs or by a real run
(docs/private-general.md lists the evidence). ``error`` means private content can reach
a general conversation or leave the laptop; ``warn`` means a residual risk to accept
knowingly.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

LOCAL_PROVIDERS = ("ollama", "local", "lmstudio", "llamacpp")
LOCAL_EMBEDDINGS = ("ollama", "none", "local")


@dataclass(frozen=True)
class Finding:
    level: str  # "error" | "warn"
    rule: str
    detail: str

    def line(self) -> str:
        return f"[{self.level}] {self.rule}: {self.detail}"


def _norm(path: str) -> tuple[str, ...]:
    """Comparable path parts; handles Windows and POSIX spellings, case-insensitive."""
    text = str(path).strip().replace("\\", "/")
    pure = PureWindowsPath(text) if (len(text) > 1 and text[1] == ":") else PurePosixPath(text)
    return tuple(p.lower() for p in pure.parts if p not in ("/", ""))


def _inside(child: str, parent: str) -> bool:
    c, p = _norm(child), _norm(parent)
    return len(c) >= len(p) and c[: len(p)] == p


def _extra_paths(section: dict | None) -> list[str]:
    raw = (((section or {}).get("memory") or {}).get("search") or {}).get("extraPaths") or []
    return [e["path"] if isinstance(e, dict) else str(e) for e in raw]


def _provider(model: str) -> str:
    return str(model).split("/", 1)[0].lower()


def audit(
    cfg: dict,
    general: str = "main",
    private: str = "private",
    local_only: bool = False,
) -> list[Finding]:
    """Return findings for an OpenClaw config dict (``openclaw config get`` output)."""
    out: list[Finding] = []
    agents = (cfg.get("agents") or {}).get("entries") or {}
    defaults = (cfg.get("agents") or {}).get("defaults") or {}
    g, p = agents.get(general), agents.get(private)
    if g is None or p is None:
        missing = [a for a, v in ((general, g), (private, p)) if v is None]
        return [Finding("error", "agents", f"agent not configured: {', '.join(missing)}")]

    g_ws = g.get("workspace") or defaults.get("workspace") or ""
    p_ws = p.get("workspace") or ""
    if not p_ws or not g_ws or _norm(p_ws) == _norm(g_ws):
        out.append(Finding("error", "workspace", "private needs its own workspace"))
    elif _inside(p_ws, g_ws) or _inside(g_ws, p_ws):
        out.append(Finding("error", "workspace", "one workspace is inside the other"))

    # Global extraPaths are added to every agent, the general one included.
    for path in _extra_paths(cfg):
        if p_ws and _inside(path, p_ws):
            out.append(Finding("error", "extraPaths", f"global memory path {path} is private"))
    for path in _extra_paths(g):
        if p_ws and _inside(path, p_ws):
            out.append(Finding("error", "extraPaths", f"general agent indexes {path}"))
    if g_ws and not any(_inside(path, g_ws) for path in _extra_paths(p)):
        out.append(
            Finding("warn", "extraPaths", "private agent does not see general memory (optional)")
        )

    # Session tools: cross-agent reads are on by default (visibility "all").
    tools = cfg.get("tools") or {}
    visibility = (tools.get("sessions") or {}).get("visibility", "all")
    if visibility == "all" and (tools.get("agentToAgent") or {}).get("enabled", True):
        out.append(
            Finding(
                "error",
                "sessions",
                "general can read private chats through session tools: set "
                'tools.sessions.visibility = "agent" or tools.agentToAgent.enabled = false',
            )
        )

    # File and command tools of the general agent can open any file on disk.
    g_tools = g.get("tools") or {}
    fs_only = (g_tools.get("fs") or {}).get(
        "workspaceOnly", (tools.get("fs") or {}).get("workspaceOnly", False)
    )
    if not fs_only:
        out.append(
            Finding(
                "error",
                "files",
                "general agent file tools can open the private workspace: "
                "set agents.entries.<general>.tools.fs.workspaceOnly = true",
            )
        )
    exec_security = (g_tools.get("exec") or {}).get(
        "security", (tools.get("exec") or {}).get("security", "")
    )
    if exec_security != "deny" and not (g.get("sandbox") or {}).get("mode"):
        out.append(
            Finding(
                "warn",
                "commands",
                "general agent can run commands, which can read any file; "
                "accept knowingly or deny exec / use a sandbox",
            )
        )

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
                        f"private agent model {m or '(default)'} "
                        "is not local: private memory would be sent to a provider",
                    )
                )
        search = (p.get("memory") or {}).get("search") or {}
        emb = search.get("provider") or ((cfg.get("memory") or {}).get("search") or {}).get(
            "provider", "auto"
        )
        if str(emb).lower() not in LOCAL_EMBEDDINGS:
            out.append(
                Finding(
                    "error",
                    "embeddings",
                    f"private memory embeddings use {emb!r} "
                    "(auto = OpenAI): set memory.search.provider to ollama",
                )
            )
    return out
