"""What to try for each symptom, in order, and the one step the owner does if all fail.

Tier 1 = restart, tier 2 = diagnose and apply a known fix. Anything that needs a
sign-in, money, or an outward action is never automated: it becomes the owner step.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ai_workbench.doctor.checks import check_gateway
from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.model import Status
from ai_workbench.doctor.state import DoctorState
from ai_workbench.doctor.system import System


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


def wait_until_ready(ctx: Ctx) -> tuple[bool, str]:
    """Poll the Gateway until it is ready or the startup grace runs out.

    This is what stops "Gateway asked us to retry": nothing counts as recovered,
    and nothing is sent, until /readyz says ready.
    """
    start = ctx.sys.monotonic()
    while ctx.sys.monotonic() - start < ctx.cfg.startup_grace_s:
        res = check_gateway(ctx.sys, ctx.cfg, None)
        if res.status in (Status.OK, Status.DEGRADED) and res.symptom != "gateway_not_ready":
            return True, f"就緒，用了 {ctx.sys.monotonic() - start:.0f} 秒"
        ctx.sys.sleep(10)
    return False, f"{ctx.cfg.startup_grace_s:g} 秒內沒有就緒"


# Counts Gateway supervisors. Two at once fight over the port: the loser retries every
# 33 s and opens a terminal window each time (laptop, 2026-12-14).
SUPERVISOR_COUNT = [
    "powershell",
    "-NoProfile",
    "-NonInteractive",
    "-Command",
    "@(Get-CimInstance Win32_Process -Filter \"Name='node.exe'\" | Where-Object "
    "{ $_.CommandLine -like '*gateway*--task-supervisor*' }).Count",
]


def _supervisor_running(ctx: Ctx) -> bool:
    res = ctx.sys.run(SUPERVISOR_COUNT, 60)
    return res.rc == 0 and res.out.strip().isdigit() and int(res.out) > 0


def _launch_hidden(ctx: Ctx) -> tuple[bool, str]:
    res = ctx.sys.launch(["wscript.exe", "//B", "//Nologo", ctx.cfg.gateway_launcher])
    if res.rc != 0:
        return False, f"啟動失敗：{_tail(res.err)}"
    return wait_until_ready(ctx)


def _restart_gateway(ctx: Ctx) -> tuple[bool, str]:
    if ctx.cfg.gateway_launcher:
        stop = ctx.sys.run([ctx.cfg.openclaw, "gateway", "stop"], 900)
        if stop.rc == 0 and not _supervisor_running(ctx):
            ctx.state.record_restart(ctx.sys.now())
            return _launch_hidden(ctx)
        # Could not stop it cleanly: let the CLI replace it rather than add a second one.
    res = ctx.sys.run([ctx.cfg.openclaw, "gateway", "restart"], 900)
    ctx.state.record_restart(ctx.sys.now())
    if res.rc != 0:
        start = ctx.sys.run([ctx.cfg.openclaw, "gateway", "start"], 900)
        if start.rc != 0:
            return False, f"重啟失敗：{_tail(res.err or res.out)}；啟動也失敗：{_tail(start.err)}"
    return wait_until_ready(ctx)


def _start_gateway(ctx: Ctx) -> tuple[bool, str]:
    if _supervisor_running(ctx):
        ok, note = wait_until_ready(ctx)
        return ok, f"已有一份正在啟動，不再多開；{note}"
    if ctx.cfg.gateway_launcher:
        ctx.state.record_restart(ctx.sys.now())
        return _launch_hidden(ctx)
    res = ctx.sys.run([ctx.cfg.openclaw, "gateway", "start"], 900)
    ctx.state.record_restart(ctx.sys.now())
    if res.rc != 0:
        return False, f"啟動失敗：{_tail(res.err or res.out)}"
    return wait_until_ready(ctx)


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


RESTART = Step("重啟 Gateway", 1, _restart_gateway, restarts_gateway=True)
START = Step("啟動 Gateway", 1, _start_gateway, restarts_gateway=True)
DOCTOR = Step("openclaw doctor --fix 後重啟", 2, _doctor_fix_then_restart, restarts_gateway=True)
TAILSCALE_UP = Step("tailscale up 重新連線", 2, _tailscale_up)
INSTALL_GH = Step("用 winget 重新安裝 gh", 2, _install_gh)
CLEANUP = Step("清理暫存檔", 2, _cleanup)


def _reboot(cfg: DoctorConfig) -> str:
    return "把筆電重新開機。開機後平台會自己啟動，並在 5 分鐘內再檢查一次。"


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
            f"在筆電開「終端機」，貼上 `{cfg.openclaw} models auth login --provider openai`"
            "，照畫面用 ChatGPT 帳號登入一次。"
        ),
    ),
    "model_auth_expiring": Plan(act_when_degraded=False),
    "model_auth_unknown": Plan(act_when_degraded=False),
    "model_runtime_unavailable": Plan(act_when_degraded=False),
    "openclaw_cli_slow": Plan(act_when_degraded=False),
    "openclaw_cli_broken": Plan(
        [], lambda cfg: "在對話裡跟 Claude 說「OpenClaw 指令壞了，幫我在筆電上修」。"
    ),
    "gh_missing": Plan(
        [INSTALL_GH], lambda cfg: "在筆電開「終端機」，貼上 `winget install GitHub.cli`。"
    ),
    "gh_logged_out": Plan(
        [],
        lambda cfg: (
            f"在筆電對 {cfg.gh_login_script} 按右鍵 →「用 PowerShell 執行」，瀏覽器跳出來後按授權。"
        ),
    ),
    "gh_offline": Plan(act_when_degraded=False),
    "disk_low": Plan([CLEANUP], act_when_degraded=True),
    "disk_full": Plan(
        [CLEANUP],
        lambda cfg: "打開「設定 → 系統 → 儲存空間 → 暫存檔案」，按「移除檔案」。",
    ),
}
