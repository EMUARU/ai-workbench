"""What to try for each symptom, in order, and the one step the owner does if all fail.

Tier 1 = restart, tier 2 = diagnose and apply a known fix. Anything that needs a
sign-in, money, or an outward action is never automated: it becomes the owner step.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from ai_workbench.doctor.checks import (
    SKILL_ERRORS,
    check_gateway,
    check_secretary,
    plain,
    skill_reviews,
)
from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.state import DoctorState, save_state
from ai_workbench.doctor.system import System
from ai_workbench.skills.review import MOVABLE, bundled, through_link


@dataclass
class Ctx:
    sys: System
    cfg: DoctorConfig
    state: DoctorState


StepFn = Callable[[Ctx], tuple[bool, str]]


@dataclass(frozen=True)
class Step:
    name: str
    tier: int
    run: StepFn
    restarts_gateway: bool = False


@dataclass(frozen=True)
class Plan:
    steps: list[Step] = field(default_factory=list)
    owner_step: Callable[[DoctorConfig], str] = lambda cfg: ""
    # For a DEGRADED result: act only after this many rounds in a row (None = never act)
    act_when_degraded: bool = True


def _tail(text: str, n: int = 300) -> str:
    text = " ".join(text.split())
    return text[-n:]


def gateway_ready(sys: System, cfg: DoctorConfig) -> bool:
    res = check_gateway(sys, cfg, None)
    return res.status in (Status.OK, Status.DEGRADED) and res.symptom != "gateway_not_ready"


def wait_until_ready(ctx: Ctx, limit_s: float | None = None) -> tuple[bool, str]:
    """Poll the Gateway until it is ready or the limit (default: startup grace) runs out.

    This is what stops "Gateway asked us to retry": nothing counts as recovered,
    and nothing is sent, until /readyz says ready.
    """
    limit = ctx.cfg.startup_grace_s if limit_s is None else limit_s
    start = ctx.sys.monotonic()
    while ctx.sys.monotonic() - start < limit:
        if gateway_ready(ctx.sys, ctx.cfg):
            return True, f"就緒，用了 {ctx.sys.monotonic() - start:.0f} 秒"
        ctx.sys.sleep(10)
    return False, f"{limit:g} 秒內沒有就緒"


def supervisor_count_command(cfg: DoctorConfig) -> list[str]:
    """Count supervisors of *our* Gateway (matched by port); exit 1 if that cannot be told."""
    port = urlsplit(cfg.gateway_url).port or 18789
    script = (
        "try { $n = @(Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" "
        "-ErrorAction Stop) } catch { exit 1 }; "
        f"$c = @($n | Where-Object {{ $_.CommandLine -like "
        f"'*gateway*--port {port} *--task-supervisor*' }}).Count; "
        # An unreadable command line (another user, elevated) could be the supervisor.
        "if ($c -eq 0 -and @($n | Where-Object { -not $_.CommandLine }).Count) { exit 2 }; $c"
    )
    return ["powershell", "-NoProfile", "-NonInteractive", "-Command", script]


def _supervisors(ctx: Ctx) -> int | None:
    """Running Gateway supervisors, or None when unknown.

    Two at once fight over the port: the loser retries every 33 s and opens a terminal
    window each time (laptop, 2026-12-14). So unknown must never be read as zero.
    """
    res = ctx.sys.run(supervisor_count_command(ctx.cfg), 60)
    out = res.out.strip()
    return int(out) if res.rc == 0 and out.isdecimal() else None


def _launcher(ctx: Ctx) -> str:
    """The hidden launcher, or "" when unset or missing: a window beats a dead Gateway."""
    path = ctx.cfg.gateway_launcher
    return path if path and Path(path).is_file() else ""


def _ask_setup(ctx: Ctx) -> tuple[bool, str]:
    """The setup program holds the Gateway and never runs two; it only has to be asked."""
    file = Path(ctx.cfg.gateway_restart_file)
    if (
        ctx.state.restarts_within(ctx.sys.now(), timedelta(hours=1))
        >= ctx.cfg.max_restarts_per_hour
    ):
        return False, "一小時內已重啟到上限，不再重啟"
    ctx.state.record_restart(ctx.sys.now())
    try:
        file.touch()
    except OSError as exc:
        return False, f"沒辦法要求重啟：{type(exc).__name__}"
    ctx.sys.sleep(10)  # until the old one is gone, "ready" could still be its answer
    return wait_until_ready(ctx)


def _start_if_absent(ctx: Ctx) -> tuple[bool, str]:
    """The only way doctor starts a Gateway: never next to an existing supervisor."""
    if ctx.cfg.gateway_restart_file:
        return _ask_setup(ctx)
    count = _supervisors(ctx)
    if count is None:
        return False, "無法確認是否已有 Gateway 在啟動，為免多開一份，這次不啟動"
    if count > 0:
        ok, note = wait_until_ready(ctx, ctx.cfg.boot_grace_s)
        return ok, f"已有一份正在啟動，不再多開；{note}"
    if (
        ctx.state.restarts_within(ctx.sys.now(), timedelta(hours=1))
        >= ctx.cfg.max_restarts_per_hour
    ):
        return False, "一小時內已重啟到上限，不再重啟"
    ctx.state.record_restart(ctx.sys.now())
    launcher = _launcher(ctx)
    if launcher:
        res = ctx.sys.launch(["wscript.exe", "//B", "//Nologo", launcher])
    else:
        res = ctx.sys.run([ctx.cfg.openclaw, "gateway", "start"], 900)
    if res.rc != 0:
        return False, f"啟動失敗：{_tail(res.err or res.out)}"
    return wait_until_ready(ctx)


def _restart_gateway(ctx: Ctx) -> tuple[bool, str]:
    if ctx.cfg.gateway_restart_file:
        return _ask_setup(ctx)
    if _launcher(ctx):
        stop = ctx.sys.run([ctx.cfg.openclaw, "gateway", "stop"], 900)
        if stop.rc == 0 and _supervisors(ctx) == 0:
            return _start_if_absent(ctx)
        # Could not stop it cleanly: let the CLI replace it rather than add a second one.
    res = ctx.sys.run([ctx.cfg.openclaw, "gateway", "restart"], 900)
    ctx.state.record_restart(ctx.sys.now())
    ok, note = wait_until_ready(ctx)
    if ok or res.rc == 0:
        return ok, note
    # A failed restart may still have launched one; it had the wait above to show up.
    ok, note = _start_if_absent(ctx)
    return ok, f"重啟失敗：{_tail(res.err or res.out)}；{note}"


def _doctor_fix_then_restart(ctx: Ctx) -> tuple[bool, str]:
    if not ctx.cfg.allow_doctor_fix:
        return False, "設定不允許自動執行 openclaw doctor --fix"
    fix = ctx.sys.run([ctx.cfg.openclaw, "doctor", "--fix", "--non-interactive"], 900)
    note = f"doctor --fix 結束碼 {fix.rc}：{_tail(fix.out or fix.err, 200)}"
    ok, after = _restart_gateway(ctx)
    return ok, f"{note}；{after}"


def _tailscale_up(ctx: Ctx) -> tuple[bool, str]:
    res = ctx.sys.run([ctx.cfg.tailscale, "up"], 120)
    return res.rc == 0, _tail(res.err or res.out) or f"結束碼 {res.rc}"


def _install_gh(ctx: Ctx) -> tuple[bool, str]:
    cmd = [
        ctx.cfg.winget,
        "install",
        "--id",
        "GitHub.cli",
        "-e",
        "--silent",
        "--accept-package-agreements",
        "--accept-source-agreements",
    ]
    res = ctx.sys.run(cmd, 900)
    return res.rc == 0, _tail(res.out or res.err) or f"結束碼 {res.rc}"


def _cleanup(ctx: Ctx) -> tuple[bool, str]:
    if not ctx.cfg.cleanup_dirs:
        return False, "沒有設定可清理的暫存資料夾"
    removed = sum(
        ctx.sys.clean_old_files(d, ctx.cfg.cleanup_min_age_days) for d in ctx.cfg.cleanup_dirs
    )
    return True, f"清掉 {removed} 個舊暫存檔"


SECRETARY_STARTS_PER_HOUR = 3
SECRETARY_START_S = 60
SECRETARY_SETTLE_S = 5  # still there after this long: it did not stop right after starting


def _start_secretary(ctx: Ctx) -> tuple[bool, str]:
    """Start the watcher the way the Startup shortcut does, and see it take its lock."""
    now = ctx.sys.now()
    recent = [
        t
        for t in ctx.state.secretary_starts
        if now - datetime.fromisoformat(t) < timedelta(hours=1)
    ]
    if len(recent) >= SECRETARY_STARTS_PER_HOUR:
        return False, "一小時內已啟動 3 次還是一直結束，不再啟動"
    ctx.state.secretary_starts = [*recent, now.isoformat()]
    # Saved before the start: if doctor dies while waiting below, the attempt still counts.
    save_state(Path(ctx.cfg.state_dir) / "state.json", ctx.state)
    # The same interpreter as doctor: both live in one environment, pythonw has no window.
    if ctx.cfg.gateway_restart_file:  # the setup program holds this one too: ask, never a second
        try:
            Path(ctx.cfg.gateway_restart_file).with_name("restart-secretary").touch()
        except OSError as exc:
            return False, f"沒辦法要求重啟：{type(exc).__name__}"
    else:
        cmd = [sys.executable, "-m", "ai_workbench.secretary"]
        res = ctx.sys.launch([*cmd, "--config", ctx.cfg.secretary_config, "watch"])
        if res.rc != 0:
            return False, f"啟動失敗：{_tail(res.err)}"
    start = ctx.sys.monotonic()
    while ctx.sys.monotonic() - start < SECRETARY_START_S:
        if check_secretary(ctx.sys, ctx.cfg, None).status is Status.OK:
            ctx.sys.sleep(SECRETARY_SETTLE_S)
            if check_secretary(ctx.sys, ctx.cfg, None).status is Status.OK:
                return True, "已重新啟動"
            break
        ctx.sys.sleep(1)
    return False, "啟動了但馬上結束"


def _move_out_skills(ctx: Ctx) -> tuple[bool, str]:
    """An unread skill becomes a draft; it is used again once it was read (docs/skills.md)."""
    moved, left = [], []
    try:
        reviews, dirs = skill_reviews(ctx.cfg)
        for root in filter(Path.is_dir, dirs):
            # taking away what OpenClaw ships, or what another program uses, would break it
            fixed = bool(bundled(root)) or through_link(root)
            for state, folder in reviews.check([root]):
                if fixed or state not in MOVABLE:
                    left.append(plain(folder.name))
                    continue
                try:
                    reviews.move_out(folder)
                    moved.append(plain(folder.name))
                except (OSError, ValueError):  # one that is in use does not protect the others
                    left.append(plain(folder.name))
    except SKILL_ERRORS as exc:
        return False, f"移不走（{type(exc).__name__}）"
    text = f"移到待讀區：{'、'.join(moved)}" if moved else "沒有移動"
    return not left, text + (f"；要人看：{'、'.join(left)}" if left else "")


RESTART = Step("重啟 Gateway", 1, _restart_gateway, restarts_gateway=True)
# Not budgeted as a step: waiting for one that is already booting is always allowed.
START = Step("啟動 Gateway", 1, _start_if_absent)
DOCTOR = Step("openclaw doctor --fix 後重啟", 2, _doctor_fix_then_restart, restarts_gateway=True)
TAILSCALE_UP = Step("tailscale up 重新連線", 2, _tailscale_up)
INSTALL_GH = Step("用 winget 重新安裝 gh", 2, _install_gh)
START_SECRETARY = Step("啟動祕書背景程序", 1, _start_secretary)
MOVE_OUT_SKILLS = Step("沒讀過的技能移到待讀區", 1, _move_out_skills)
CLEANUP = Step("清理暫存檔", 2, _cleanup)


def _reboot(cfg: DoctorConfig) -> str:
    return "把筆電重新開機。開機後平台會自己啟動，並在 5 分鐘內再檢查一次。"


def _setup_app(cfg: DoctorConfig) -> str:
    """The step for someone who installed with the setup program; "" for the others."""
    return f"打開「{cfg.setup_app}」，按「檢查並修好」。" if cfg.setup_app else ""


def _ask_claude_openclaw(cfg: DoctorConfig) -> str:
    return _setup_app(cfg) or "在對話裡跟 Claude 說「OpenClaw 指令壞了，幫我在筆電上修」。"


def _ask_claude_secretary(cfg: DoctorConfig) -> str:
    return _setup_app(cfg) or "在對話裡跟 Claude 說「祕書背景程序起不來，幫我在筆電上修」。"


def _ask_about_skills(cfg: DoctorConfig) -> str:
    return "在對話裡說「有技能沒檢查過，先停用，讀過再決定」。"


PLAYBOOK: dict[str, Plan] = {
    "gateway_down": Plan([START, DOCTOR], _reboot),
    "gateway_unresponsive": Plan([RESTART, DOCTOR], _reboot),
    "gateway_not_ready": Plan([RESTART, DOCTOR], _reboot),
    "gateway_slow": Plan([RESTART], _reboot),
    "tailscale_stopped": Plan(
        [TAILSCALE_UP], lambda cfg: "在筆電右下角點 Tailscale 圖示，按 Connect。"
    ),
    "tailscale_needs_login": Plan(
        [], lambda cfg: "在筆電右下角點 Tailscale 圖示，按 Log in，用原本的帳號登入。"
    ),
    "tailscale_missing": Plan(
        [], lambda cfg: "到 tailscale.com/download 重新安裝 Tailscale，並用原本的帳號登入。"
    ),
    "tailscale_serve_missing": Plan([RESTART], _reboot),
    "model_auth_failed": Plan(
        [],
        lambda cfg: (
            f"打開「{cfg.setup_app}」，按 ChatGPT 旁邊的「登入」。"
            if cfg.setup_app
            else f"在筆電開「終端機」，貼上 `{cfg.openclaw} models auth login --provider openai"
            " --agent main`，照畫面用 ChatGPT 帳號登入一次。"
        ),
    ),
    "model_auth_expiring": Plan(act_when_degraded=False),
    "model_auth_unknown": Plan(act_when_degraded=False),
    "model_runtime_unavailable": Plan(act_when_degraded=False),
    "openclaw_cli_slow": Plan(act_when_degraded=False),
    "openclaw_cli_broken": Plan([], _ask_claude_openclaw),
    "gh_missing": Plan(
        [INSTALL_GH], lambda cfg: "在筆電開「終端機」，貼上 `winget install GitHub.cli`。"
    ),
    "gh_logged_out": Plan(
        [],
        lambda cfg: (
            f"打開「{cfg.setup_app}」，按 GitHub 旁邊的「登入」。"
            if cfg.setup_app
            else f"在筆電對 {cfg.gh_login_script} 按右鍵 →「用 PowerShell 執行」，"
            "瀏覽器跳出來後按授權。"
            if cfg.gh_login_script
            else f"在筆電開「終端機」，貼上 `{cfg.gh} auth login --web`，瀏覽器跳出來後按授權。"
        ),
    ),
    "gh_offline": Plan(act_when_degraded=False),
    "secretary_down": Plan([START_SECRETARY], _ask_claude_secretary),
    "secretary_config_bad": Plan([], _ask_claude_secretary),
    "skills_unread": Plan([MOVE_OUT_SKILLS], _ask_about_skills),
    "skills_unreadable": Plan([], _ask_about_skills),
    "disk_low": Plan([CLEANUP], act_when_degraded=True),
    "disk_full": Plan(
        [CLEANUP],
        lambda cfg: "打開「設定 → 系統 → 儲存空間 → 暫存檔案」，按「移除檔案」。",
    ),
}
