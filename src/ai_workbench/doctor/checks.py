"""Health checks. Each returns a :class:`CheckResult` and never raises."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.model import CheckResult, Status
from ai_workbench.doctor.system import System
from ai_workbench.skills.review import ReviewError, Reviews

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


# Profile states that only a fresh sign-in can fix (OpenClaw auth-credential semantics).
SIGN_IN_BROKEN = {"refresh_failed", "expired", "missing", "missing_credential"}
SIGN_IN_OK = {"ok", "expiring", "static"}


def _profiles(data: dict) -> list[dict]:
    raw = ((data.get("auth") or {}).get("oauth") or {}).get("profiles") or []
    items = raw.values() if isinstance(raw, dict) else raw
    return [p for p in items if isinstance(p, dict)]


def _state(profile: dict) -> str:
    reason = str(profile.get("reasonCode") or "")
    return reason if reason in SIGN_IN_BROKEN else str(profile.get("status") or reason)


def check_model_auth(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """Model sign-in (ChatGPT/Codex) is usable. No model call, no quota used.

    Reads ``openclaw models status --json`` and asks for a new sign-in only when a
    stored profile is in a state that only a sign-in fixes and no profile of the
    same provider is still fine. ``models status --check`` is not used for this:
    it also exits 1 for an unavailable agent runtime or indeterminate readiness
    while the sign-in is fine (seen on the laptop 2026-12-11).
    """
    name = "model_auth"
    res = sys.run([cfg.openclaw, "models", "status", "--json"], cfg.cli_timeout_s)
    if res.missing:
        return CheckResult(name, Status.FAIL, "openclaw_cli_broken", "OpenClaw 指令無法執行")
    if res.timed_out:
        # This command normally takes ~30 s and is slower while other CLI calls run;
        # a slow run is logged, not reported as broken (false alarm on 2026-12-11).
        return CheckResult(
            name,
            Status.DEGRADED,
            "openclaw_cli_slow",
            f"OpenClaw 指令超過 {cfg.cli_timeout_s:g} 秒沒回應，先記錄",
        )
    try:
        data = json.loads(res.out)
        if not isinstance(data, dict):
            raise ValueError("not an object")
    except ValueError:
        # Unknown output is never a reason to ask the owner to sign in again.
        return CheckResult(
            name, Status.DEGRADED, "model_auth_unknown", "讀不懂模型登入狀態，先記錄不處理"
        )

    by_provider: dict[str, set[str]] = {}
    for prof in _profiles(data):
        by_provider.setdefault(str(prof.get("provider") or "?"), set()).add(_state(prof))
    broken = sorted(
        prov
        for prov, states in by_provider.items()
        if states & SIGN_IN_BROKEN and not states & SIGN_IN_OK
    )
    if broken:
        return CheckResult(
            name, Status.FAIL, "model_auth_failed", f"模型登入失效（{', '.join(broken)}）"
        )
    if any("expiring" in states for states in by_provider.values()):
        return CheckResult(name, Status.DEGRADED, "model_auth_expiring", "模型登入快到期")

    routes = (data.get("auth") or {}).get("runtimeAuthRoutes") or []
    for route in routes.values() if isinstance(routes, dict) else routes:
        if not isinstance(route, dict):
            continue
        if route.get("runtimeStatus") == "unavailable" and route.get("authStatus") == "usable":
            detail = str(route.get("runtimeDetail") or route.get("runtimeReason") or "")
            return CheckResult(
                name,
                Status.DEGRADED,
                "model_runtime_unavailable",
                f"登入正常，但有一條模型執行路線不可用：{detail}"[:200],
            )
    return CheckResult(name, Status.OK)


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


def check_secretary(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """The secretary's background watcher is running (it holds a lock while it lives)."""
    # Imported here: the secretary package itself imports doctor's modules.
    from ai_workbench.secretary import watcher
    from ai_workbench.secretary.config import load_config

    name = "secretary"
    try:
        up = watcher.alive(load_config(cfg.secretary_config))
    except (OSError, ValueError) as exc:
        detail = f"讀不到祕書設定（{type(exc).__name__}）"
        return CheckResult(name, Status.FAIL, "secretary_config_bad", detail)
    if up:
        return CheckResult(name, Status.OK)
    return CheckResult(name, Status.FAIL, "secretary_down", "祕書背景程序沒有在跑")


SKILL_ERRORS = (OSError, ValueError, TypeError, RuntimeError)  # wrong settings or record


def plain(name: str) -> str:
    """A file name that can always be written to the incident log."""
    return name.encode("utf-8", "replace").decode()


def skill_reviews(cfg: DoctorConfig) -> tuple[Reviews, list[Path]]:
    """The record and the folders, or an error when moving skills could do harm."""
    if not isinstance(cfg.skill_dirs, list) or not all(isinstance(d, str) for d in cfg.skill_dirs):
        raise ReviewError("skill_dirs 要是清單")
    dirs = [Path(d).expanduser() for d in cfg.skill_dirs]
    home = Path(cfg.skills_home).expanduser()
    for path in (*dirs, home):
        if not path.is_absolute() or path == Path(path.anchor):
            raise ReviewError(f"要寫完整路徑：{path}")
    if any(home.is_relative_to(d) for d in dirs):
        raise ReviewError("skills_home 不能放在技能資料夾裡")
    reviews = Reviews(home)
    if not reviews.file.is_file():  # a wrong path or a first run: every skill would look unread
        raise ReviewError("還沒有審查紀錄，先登記現有的技能")
    return reviews, dirs


def check_skills(sys: System, cfg: DoctorConfig, _: datetime | None) -> CheckResult:
    """Every installed skill is one that was read, unchanged since (docs/skills.md)."""
    name = "skills"
    try:
        reviews, dirs = skill_reviews(cfg)
        bad = reviews.check(dirs)
    except SKILL_ERRORS as exc:
        detail = str(exc) if isinstance(exc, ReviewError) else type(exc).__name__
        detail = f"讀不到技能或審查紀錄（{detail}）"
        return CheckResult(name, Status.FAIL, "skills_unreadable", detail)
    if not bad:
        return CheckResult(name, Status.OK)
    words = {"unread": "沒讀過", "changed": "被改過", "link": "是連結"}
    words |= {"retired": "已經下架", "learned": "自己學的"}
    words |= {"loose": "SKILL.md 放錯層", "unreadable": "打不開"}
    shown = "、".join(f"{plain(folder.name)}（{words[state]}）" for state, folder in bad[:5])
    return CheckResult(name, Status.FAIL, "skills_unread", f"{len(bad)} 個技能要檢查：{shown}")


def enabled_checks(cfg: DoctorConfig) -> list[Check]:
    checks: list[Check] = [check_gateway]
    if cfg.check_tailscale:
        checks.append(check_tailscale)
    if cfg.check_model_auth:
        checks.append(check_model_auth)
    if cfg.check_gh:
        checks.append(check_gh)
    if cfg.secretary_config:
        checks.append(check_secretary)
    if cfg.skill_dirs or cfg.skills_home:
        checks.append(check_skills)
    checks.append(check_disk)
    return checks


CHECKS_BY_NAME: dict[str, Check] = {
    "gateway": check_gateway,
    "tailscale": check_tailscale,
    "model_auth": check_model_auth,
    "github": check_gh,
    "secretary": check_secretary,
    "skills": check_skills,
    "disk": check_disk,
}
