"""Phone push through ntfy, independent of OpenClaw.

OpenClaw 2026.12.8 only sends event pushes to *paired* devices, but a phone
that signs in through Tailscale skips pairing, so it only ever gets test pushes.
The secretary therefore pushes itself: one short title per event to an ntfy
topic the phone app subscribes to. The title says only that something is
waiting (a count, how urgent); the content stays in OpenClaw, because the push
passes through the ntfy server.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable

from ai_workbench.secretary import persona as _persona
from ai_workbench.secretary.config import SecretaryConfig

Sender = Callable[[str, bytes, dict[str, str], float], int]


def _http_post(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> int:
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"ntfy_server must be an http(s) URL: {url}")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
        return resp.status


SEND: Sender = _http_post  # tests replace this


def enabled(cfg: SecretaryConfig) -> bool:
    return bool(cfg.ntfy_enabled and cfg.ntfy_topic)


def payload(cfg: SecretaryConfig, title: str, priority: int = 3, message: str = "") -> dict:
    """ntfy JSON publish (JSON keeps Chinese titles out of HTTP headers)."""
    body = {
        "topic": cfg.ntfy_topic,
        "title": title[:120],
        "message": message or cfg.ntfy_message,
        "priority": max(1, min(5, priority)),
        "tags": ["bell"],
    }
    if cfg.ntfy_click:
        body["click"] = cfg.ntfy_click
    return body


def send(cfg: SecretaryConfig, title: str, priority: int = 3, message: str = "") -> bool:
    """Push one title; False (never an exception) when off or unreachable."""
    if not enabled(cfg):
        return False
    headers = {"Content-Type": "application/json"}
    if cfg.ntfy_token:
        headers["Authorization"] = f"Bearer {cfg.ntfy_token}"
    data = json.dumps(payload(cfg, title, priority, message), ensure_ascii=False).encode("utf-8")
    try:
        status = SEND(cfg.ntfy_server.rstrip("/"), data, headers, 15.0)
    except Exception:  # noqa: BLE001 - a lost push must not break the check-in
        return False
    return 200 <= status < 300


def checkin_title(
    count: int, urgent: int, critical: int, persona: _persona.Persona = _persona.LEGACY
) -> tuple[str, int]:
    who = persona.chief
    if critical:
        return f"{who}：{count} 件新事，{critical} 件非常緊急", 5
    if urgent:
        return f"{who}：{count} 件新事，{urgent} 件急", 4
    return f"{who}：{count} 件新事", 3


BRIEF_KINDS = {"morning": "晨報", "evening": "晚間收尾", "weekly": "週回顧"}
# Today's titles, kept for callers that have no persona.
BRIEF_TITLES = {kind: f"{_persona.LEGACY_CHIEF}：{label}" for kind, label in BRIEF_KINDS.items()}


def brief_title(kind: str, persona: _persona.Persona = _persona.LEGACY) -> str:
    return f"{persona.chief}：{BRIEF_KINDS[kind]}"
