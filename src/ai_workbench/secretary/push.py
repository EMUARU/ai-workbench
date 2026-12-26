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
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta

from ai_workbench.secretary import persona as _persona
from ai_workbench.secretary.config import SecretaryConfig

Sender = Callable[[str, bytes, dict[str, str], float], int]


def _http_post(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> int:
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"ntfy_server must be an http(s) URL: {url}")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
        return resp.status


def _http_get(url: str, headers: dict[str, str], timeout_s: float) -> bytes:
    if not url.startswith(("https://", "http://")):
        raise ValueError(f"ntfy_server must be an http(s) URL: {url}")
    req = urllib.request.Request(url, headers=headers)  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310
        raw = resp.read(MAX_POLL_BYTES + 1)
    if len(raw) > MAX_POLL_BYTES:  # cut short: "not in there" would mean nothing
        raise ValueError("ntfy's answer is too long")
    return raw


MAX_POLL_BYTES = 4_000_000
SEND: Sender = _http_post  # tests replace these
FETCH: Callable[[str, dict[str, str], float], bytes] = _http_get

ACCEPTED, REFUSED, UNKNOWN = "accepted", "refused", "unknown"
CLOCK_SLACK = timedelta(minutes=10)  # this computer's clock may differ from the server's


def enabled(cfg: SecretaryConfig) -> bool:
    return bool(cfg.ntfy_enabled and cfg.ntfy_topic)


def payload(
    cfg: SecretaryConfig, title: str, priority: int = 3, message: str = "", seq: str = ""
) -> dict:
    """ntfy JSON publish (JSON keeps Chinese titles out of HTTP headers)."""
    body = {
        "topic": cfg.ntfy_topic,
        "title": title[:120],
        "message": message or cfg.ntfy_message,
        "priority": max(1, min(5, priority)),
        "tags": ["bell"],
    }
    if seq:  # the phone replaces an earlier notification that has the same id
        body["sequence_id"] = seq
    if cfg.ntfy_click:
        body["click"] = cfg.ntfy_click
    return body


def send(cfg: SecretaryConfig, title: str, priority: int = 3, message: str = "") -> bool:
    """Push one title; False (never an exception) when off or unreachable."""
    return attempt(cfg, title, priority, message) == ACCEPTED


def _headers(cfg: SecretaryConfig) -> dict[str, str]:
    return {"Authorization": f"Bearer {cfg.ntfy_token}"} if cfg.ntfy_token else {}


def attempt(
    cfg: SecretaryConfig, title: str, priority: int = 3, message: str = "", seq: str = ""
) -> str:
    """Push once. REFUSED: the server said no, so nobody was notified. UNKNOWN: no clear
    answer, so it may or may not have gone out (see ``has``)."""
    if not enabled(cfg):
        return REFUSED
    data = json.dumps(payload(cfg, title, priority, message, seq), ensure_ascii=False)
    headers = {"Content-Type": "application/json", **_headers(cfg)}
    try:
        status = SEND(cfg.ntfy_server.rstrip("/"), data.encode("utf-8"), headers, 15.0)
    except urllib.error.HTTPError as exc:
        return REFUSED if 400 <= exc.code < 500 else UNKNOWN
    except Exception:  # noqa: BLE001 - a lost push must not break the check-in
        return UNKNOWN
    if 200 <= status < 300:
        return ACCEPTED
    return REFUSED if 400 <= status < 500 else UNKNOWN


def has(cfg: SecretaryConfig, seq: str, since: datetime) -> bool | None:
    """Did the server accept a push with this ``seq``? None: it could not be asked."""
    start = int((since - CLOCK_SLACK).timestamp())
    topic = urllib.parse.quote(cfg.ntfy_topic, safe="")
    url = f"{cfg.ntfy_server.rstrip('/')}/{topic}/json?poll=1&since={start}"
    try:
        raw = FETCH(url, _headers(cfg), 15.0)
        rows = [json.loads(line) for line in raw.decode("utf-8").split("\n") if line.strip()]
    except Exception:  # noqa: BLE001 - offline, not allowed to read, or not JSON
        return None
    return any(isinstance(r, dict) and r.get("sequence_id") == seq for r in rows)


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


def nudge_title(
    count: int, top: int, persona: _persona.Persona = _persona.LEGACY
) -> tuple[str, int]:
    return f"{persona.chief}：清單上有 {count} 件新的等你看", {3: 5, 2: 4}.get(top, 3)


def work_title(cfg: SecretaryConfig, task_id: str) -> str:
    return f"{_persona.from_config(cfg).chief}：{task_id} 做好了，等你確認"
