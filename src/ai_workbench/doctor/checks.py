"""Health checks. Each returns a :class:`CheckResult` and never raises."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime

from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.model import CheckResult, Status
from ai_workbench.doctor.system import System

Check = Callable[[System, DoctorConfig, datetime | None], CheckResult]


def _in_grace(sys: System, cfg: DoctorConfig, last_restart: datetime | None) -> bool:
    if last_restart is None:
        return False
    return (sys.now() - last_restart).total_seconds() < cfg.startup_grace_s


def check_gateway(sys: System, cfg: DoctorConfig, last_restart: datetime | None) -> CheckResult:
    """Liveness (/healthz), readiness (/readyz) and response time of the Gateway."""
    name = "gateway"
    base = cfg.gateway_url.rstrip("/")
    live = sys.http_get(f"{base}/healthz", cfg.timeout_s)
    grace = _in_grace(sys, cfg, last_restart)
    if live.status is None:
        if grace:
            return CheckResult(
                name, Status.STARTING, "gateway_starting", "Gateway 剛重啟，還在開機"
            )
        if live.elapsed_s >= cfg.timeout_s * 0.9:
            return CheckResult(
                name,
                Status.FAIL,
                "gateway_unresponsive",
                f"Gateway {cfg.timeout_s:g} 秒內沒有回應（卡住）",
                live.elapsed_s,
            )
        return CheckResult(name, Status.FAIL, "gateway_down", "Gateway 沒有在執行", live.elapsed_s)

    ready = sys.http_get(f"{base}/readyz", cfg.timeout_s)
    slowest = max(live.elapsed_s, ready.elapsed_s)
    if ready.status != 200:
        if grace:
            return CheckResult(
                name, Status.STARTING, "gateway_starting", "Gateway 還在啟動，先不送訊息", slowest
            )
        # Could be a boot we did not start (laptop just woke up): the engine waits one
        # more round before acting on a degraded result.
        return CheckResult(
            name,
            Status.DEGRADED,
            "gateway_not_ready",
            f"Gateway 活著但沒有就緒（/readyz 回 {ready.status}）",
            slowest,
        )
    if slowest >= cfg.slow_s:
        return CheckResult(
            name, Status.DEGRADED, "gateway_slow", f"Gateway 回應要 {slowest:.1f} 秒", slowest
        )
    return CheckResult(name, Status.OK, elapsed_s=slowest)


def check_tailscale(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """Tailscale is connected, and (optionally) the phone URL is still served."""
    name = "tailscale"
    res = sys.run([cfg.tailscale, "status", "--json"], 30)
    if res.missing:
        return CheckResult(name, Status.FAIL, "tailscale_missing", "找不到 Tailscale 程式")
    try:
        state = json.loads(res.out).get("BackendState", "")
    except ValueError:
        state = ""
    if state == "NeedsLogin":
        return CheckResult(name, Status.FAIL, "tailscale_needs_login", "Tailscale 登入過期")
    if state != "Running":
        detail = f"Tailscale 沒有連線（狀態：{state or '讀不到'}）"
        return CheckResult(name, Status.FAIL, "tailscale_stopped", detail)
    if cfg.check_tailscale_serve:
        serve = sys.run([cfg.tailscale, "serve", "status", "--json"], 30)
        body = serve.out.strip()
        if serve.rc != 0 or body in ("", "{}", "null"):
            return CheckResult(
                name,
                Status.FAIL,
                "tailscale_serve_missing",
                "手機用的網址（Tailscale Serve）不見了",
            )
    return CheckResult(name, Status.OK)


def check_model_auth(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """Model sign-in (ChatGPT/Codex) is usable. Uses ``models status --check``: no model call."""
    name = "model_auth"
    res = sys.run([cfg.openclaw, "models", "status", "--check"], 60)
    if res.rc == 0:
        return CheckResult(name, Status.OK)
    if res.rc == 2:
        return CheckResult(name, Status.DEGRADED, "model_auth_expiring", "模型登入快到期")
    if res.missing or res.timed_out:
        return CheckResult(name, Status.FAIL, "openclaw_cli_broken", "OpenClaw 指令無法執行")
    return CheckResult(name, Status.FAIL, "model_auth_failed", "模型登入失效或無法使用")


def check_gh(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """GitHub CLI exists and is signed in."""
    name = "github"
    res = sys.run([cfg.gh, "auth", "status"], 30)
    if res.missing:
        return CheckResult(name, Status.FAIL, "gh_missing", "GitHub 工具（gh）不見了")
    if res.rc != 0:
        if res.timed_out or "error connecting" in (res.out + res.err).lower():
            return CheckResult(name, Status.DEGRADED, "gh_offline", "暫時連不上 GitHub")
        return CheckResult(name, Status.FAIL, "gh_logged_out", "GitHub 登入失效")
    return CheckResult(name, Status.OK)


def check_disk(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    name = "disk"
    worst: tuple[str, float] | None = None
    for path in cfg.disk_paths:
        free = sys.disk_free_gb(path)
        if free is not None and (worst is None or free < worst[1]):
            worst = (path, free)
    if worst is None:
        return CheckResult(name, Status.OK, detail="沒有可檢查的磁碟")
    path, free = worst
    if free < cfg.disk_fail_gb:
        return CheckResult(name, Status.FAIL, "disk_full", f"{path} 只剩 {free:.1f} GB")
    if free < cfg.disk_warn_gb:
        return CheckResult(name, Status.DEGRADED, "disk_low", f"{path} 剩 {free:.1f} GB")
    return CheckResult(name, Status.OK)


def enabled_checks(cfg: DoctorConfig) -> list[Check]:
    checks: list[Check] = [check_gateway, check_tailscale]
    if cfg.check_model_auth:
        checks.append(check_model_auth)
    if cfg.check_gh:
        checks.append(check_gh)
    checks.append(check_disk)
    return checks


CHECKS_BY_NAME: dict[str, Check] = {
    "gateway": check_gateway,
    "tailscale": check_tailscale,
    "model_auth": check_model_auth,
    "github": check_gh,
    "disk": check_disk,
}
