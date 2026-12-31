"""Answers -> settings. Nothing here reads or writes a file.

Comparing the results of two sets of answers says exactly what an answer changed.
"""

from __future__ import annotations

import re
import shutil
import tomllib
from importlib import resources
from pathlib import Path

from ai_workbench.scopes import render as scopes
from ai_workbench.setup import phone
from ai_workbench.setup.layout import APP_NAME, WINDOWS, Layout
from ai_workbench.skills.review import LEARNED

VERSIONS = tomllib.loads(
    resources.files("ai_workbench.setup").joinpath("versions.toml").read_text("utf-8")
)
VENDORS = {"chatgpt": "openai", "claude": "anthropic"}  # account -> OpenClaw provider


def models(a: dict) -> dict[str, str]:
    """Chosen account -> model, the everyday one first."""
    return {v: a[f"{v}_model"] or VERSIONS["models"][v] for v in VENDORS if a[v]}


def auto_model(a: dict) -> bool:
    return bool(a["auto_model"] and a["chatgpt"] and a["claude"])


def github() -> str | None:
    usual = r"C:\Program Files\GitHub CLI\gh.exe"
    return shutil.which("gh") or (usual if WINDOWS and Path(usual).is_file() else None)


def prep(a: dict) -> bool:
    """Only with ChatGPT: that Claude Code gives such an agent no other tools is not tried yet
    (docs/secretary.md)."""
    return bool(a["prep"] and a["chatgpt"])


def panel_url(a: dict) -> str:
    """On this computer."""
    return f"http://127.0.0.1:{a['panel_port']}"


def phone_url(a: dict) -> str:
    """Where the phone finds the panel; "" until Tailscale is set up."""
    if not (a["phone"] and a["tailscale_login"] and a["tailscale_name"] and a["tailscale_port"]):
        return ""
    return f"https://{a['tailscale_name']}:{a['tailscale_port']}/"


def agents(a: dict) -> list[str]:
    return ["main", *(["private"] if a["private"] else [])]


def private_goes(a: dict) -> bool:
    """Private conversations are deleted: only when the owner said so."""
    return bool(a["private"] and a["private_expire"])


def secretary(a: dict, at: Layout) -> dict:
    data = at.data
    return {
        "paths": {
            "gh": github() or "gh",
            "openclaw": str(at.openclaw),
            "self_command": str(at.command("secretary")),
            "state_dir": str(at.state / "secretary"),
            "commitments_file": str(data / "secretary" / "commitments.jsonl"),
            "decisions_file": str(data / "secretary" / "decisions.jsonl"),
            "work_file": str(data / "secretary" / "work.sqlite3"),
            "incident_dir": str(data / "incidents"),
            "doctor_state_dir": str(at.state / "doctor"),
            "quota_ledger": str(data / "ledger" / "quota-daily.csv"),
            "router_config": str(at.router_toml) if auto_model(a) else "",
            "route_hints": str(at.hints) if auto_model(a) else "",
            "openclaw_config": str(at.openclaw_json),
            "backup_dir": str(data / "backups") if a["backup"] else "",
        },
        "time": {k: a[k] for k in ("timezone", "quiet_start", "quiet_end")},
        "github": {
            "github_enabled": bool(a["github"] and a["github_login"]),
            "github_login": a["github_login"],
            "github_repos": a["github_repos"],
        },
        # No budget of anybody else: fees are recorded as they come.
        "quota": {
            "usage_live_providers": [v for v in VENDORS if a[v]],
            "claude_login_renew": a["claude"],
        },
        # Without the reports the list says it, with at most one reminder in their place.
        "checkin": {"reports": a["reports"]},
        "push": {
            "ntfy_enabled": a["push"],
            "ntfy_topic": a["ntfy_topic"],
            "ntfy_click": phone_url(a),
            "ntfy_message": "點開看",
        },
        "prep": {"prep_enabled": prep(a), "prep_agent": "prep" if prep(a) else ""},
        # Not written otherwise: a limit that the owner set by hand stays.
        "private": {"private_keep_days": 30} if private_goes(a) else {},
        "persona": {"theme": a["theme"], "owner_title": a["owner_title"]},
        "persona.names": {"chief_of_staff": a["assistant_name"]} if a["assistant_name"] else {},
        "panel": {
            "panel_port": a["panel_port"],
            "panel_owner_login": a["tailscale_login"] if phone_url(a) else "",
            "panel_chat": True,
            "panel_cards": a["cards"],
            "panel_voice": a["voice"],
            "panel_private": "lock" if a["private"] else "off",
        },
        **{f"vendors.{v}": {"enabled": bool(a.get(v))} for v in ("chatgpt", "claude")},
        **{f"vendors.{v}": {"enabled": False} for v in ("codex", "muse")},
    }


def skill_dirs(a: dict, at: Layout) -> list[Path]:
    """Where OpenClaw finds skills for our agents (docs/skills.md); not all of them exist.

    Not ``~/.agents/skills``: on somebody else's computer that belongs to other programs, and
    doctor would move their skills out."""
    out = [at.openclaw_home / "skills"]
    for agent in [*agents(a), *(["prep"] if prep(a) else [])]:
        space = at.workspace(agent)
        learned = at.openclaw_home / "agents" / agent / "agent" / LEARNED
        out += [space / "skills", space / ".agents" / "skills", learned]
    return out


def doctor(a: dict, at: Layout) -> dict:
    return {
        "paths": {
            "gh": github() or "gh",
            "openclaw": str(at.openclaw),
            "tailscale": phone.program() or "tailscale",
            "state_dir": str(at.state / "doctor"),
            "incident_dir": str(at.data / "incidents"),
            "secretary_config": str(at.secretary_toml),
            "skill_dirs": [str(p) for p in skill_dirs(a, at)],
            "skills_home": str(at.skill_reviews),
            "setup_app": APP_NAME,
        },
        "gateway": {
            "gateway_url": f"http://127.0.0.1:{a['port']}",
            "gateway_restart_file": str(at.restart_file),
        },
        "checks": {
            "check_tailscale": bool(phone_url(a)),
            "check_gh": bool(a["github"] and a["github_login"]),
            "check_model_auth": a["chatgpt"],
        },
        "disk": {"disk_paths": [at.root.anchor], "cleanup_dirs": []},
    }


def router(a: dict) -> dict:
    mine = list(models(a))
    strong_first = sorted(mine, key=lambda v: v != "claude")
    everyday = ("chat", "research", "engineering", "private")
    return {
        "routes": {
            **{task: mine for task in everyday},
            **{task: strong_first for task in ("review", "hard", "writing")},
        },
        "per_turn": {"enabled": auto_model(a)},
        "per_turn.models": models(a),
        "per_turn.agents": {"main": "chat"},
    }


def openclaw(a: dict, at: Layout, python: str) -> dict:
    """What we set in openclaw.json, for ``openclaw config patch``."""
    names = list(models(a).values())
    out = scopes.render(str(at.workspace("main")), str(at.workspace("private")))
    entries = out["agents"]["entries"]
    if not a["private"]:
        entries["main"]["identity"]["name"] = "總管"
        del entries["private"]
    elif not a["private_fallback"]:
        entries["private"]["model"] = {"fallbacks": []}
    if not private_goes(a):  # empty, so that taking it back removes only these two
        out["session"] = {"maintenance": {"coldStorage": {}}}
    if prep(a):
        entries["prep"] = {
            "workspace": str(at.workspace("prep")),
            "identity": {"name": "準備"},
            "model": {"primary": models(a)["chatgpt"], "fallbacks": []},
            "skills": [],
            "tools": {"allow": ["web_search", "web_fetch"], "fs": {"workspaceOnly": True}},
            "memory": {"search": {"provider": "none"}},
        }
        out["tools"]["web"] = {"search": {"provider": "codex"}}  # with the same ChatGPT plan
    out["agents"]["defaults"] |= {
        "model": {"primary": names[0], "fallbacks": names[1:]},
        "models": {
            n: {"agentRuntime": {"id": "claude-cli"}} if n.startswith("anthropic/") else {}
            for n in names
        },
    }
    main_facts = str(at.facts("main"))
    facts = {"main": {"file": main_facts}}
    if a["private"]:
        facts["private"] = {
            "file": str(at.facts("private")),
            "alsoRead": [main_facts],
            "private": True,
        }
    out["plugins"] = {
        "entries": {
            "card-page": {
                "enabled": a["cards"],
                "hooks": {"allowConversationAccess": True, "allowPromptModification": True},
                "config": {"cardsFile": str(at.cards)},
            },
            "facts": {
                "enabled": a["facts"],
                "config": {"sessionsFile": str(at.cards), "agents": facts},
            },
            "per-turn-router": {
                "enabled": auto_model(a),
                "config": {
                    "hintsFile": str(at.hints),
                    "allowedProviders": [VENDORS[v] for v in models(a)],
                },
            },
            # what it learns in the background waits as a draft (ADR 0030)
            "skill-workshop": {"config": {"autonomous": {"mode": "propose"}}},
            # it writes to general memory by itself, from every conversation
            "memory-core": {"config": {"dreaming": {"enabled": False}}},
        }
    }
    if a["voice"]:
        hear = resources.files("ai_workbench.voice").joinpath("hear.py")
        ear = {
            "type": "cli",
            "command": str(at.voice_python),
            "args": ["-I", str(hear), str(at.voice), "{{AttachmentPath}}"],
            "capabilities": ["audio"],
            "timeoutSeconds": 110,  # the panel waits 120
        }
        out["tools"]["media"] = {"models": [ear], "audio": {"enabled": True}}
    out["telemetry"] = {"enabled": False}
    out["update"] = {"checkOnStart": False}  # versions.toml says which one was tested
    out["security"] = {
        "installPolicy": {
            "enabled": True,
            "targets": ["skill"],
            "exec": {
                "source": "exec",
                "command": python,
                "args": ["-m", "ai_workbench.skills", "--home", str(at.skill_reviews), "policy"],
                # OpenClaw starts it with nothing else, and Python on Windows needs these
                **({"passEnv": ["SYSTEMROOT", "USERPROFILE"]} if WINDOWS else {}),
            },
        }
    }
    return out


def patch(old: dict, new: dict) -> dict:
    """The merge patch from ``old`` to ``new``: only what differs, ``null`` for what went."""
    out: dict = {k: None for k in old if k not in new}
    for key, value in new.items():
        before = old.get(key)
        if isinstance(value, dict) and isinstance(before, dict):
            if deeper := patch(before, value):
                out[key] = deeper
        elif key not in old or before != value:
            out[key] = value
    return out


def rules(template: Path, python: str, at: Layout) -> str:
    """A rules template with this computer's paths, without the notes to its editors."""
    text = re.sub(r"<!--.*?-->\n*", "", template.read_text("utf-8"), flags=re.S)
    return (
        text.replace("python -m ai_workbench", f'"{python}" -m ai_workbench')
        .replace("<quota-daily.csv>", f'"{at.data / "ledger" / "quota-daily.csv"}"')
        .replace("<router.toml>", f'"{at.router_toml}"')
        .replace(" --profile <refusal-profile.json>", "")
    )
