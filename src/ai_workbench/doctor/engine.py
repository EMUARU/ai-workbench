"""One round of: check everything → repair by tier → escalate only what is left."""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ai_workbench.doctor.checks import CHECKS_BY_NAME, Check, check_model_auth, enabled_checks
from ai_workbench.doctor.config import DoctorConfig
from ai_workbench.doctor.incidents import sync_incidents, write_incident
from ai_workbench.doctor.model import CheckResult, Incident, Status, StepRecord
from ai_workbench.doctor.notify import Notifier
from ai_workbench.doctor.playbook import PLAYBOOK, Ctx
from ai_workbench.doctor.state import DoctorState
from ai_workbench.doctor.system import System


@dataclass
class RoundReport:
    results: list[CheckResult] = field(default_factory=list)
    incidents: list[Incident] = field(default_factory=list)

    @property
    def all_healthy(self) -> bool:
        return all(r.healthy for r in self.results) and not any(
            i.outcome in ("escalated", "suppressed") for i in self.incidents
        )


class Doctor:
    def __init__(
        self,
        sys: System,
        cfg: DoctorConfig,
        state: DoctorState,
        notifier: Notifier | None = None,
        checks: list[Check] | None = None,
    ) -> None:
        self.sys = sys
        self.cfg = cfg
        self.state = state
        self.notifier = notifier or Notifier(sys, cfg)
        self.checks = checks if checks is not None else enabled_checks(cfg)
        self._seq = 0
        self._gateway_unresolved = False

    # ------------------------------------------------------------------ helpers
    def _new_incident(self, r: CheckResult) -> Incident:
        self._seq += 1
        now = self.sys.now()
        return Incident(
            id=f"INC-{now:%Y%m%d-%H%M%S}-{self._seq}",
            started_at=now.isoformat(),
            check=r.check,
            symptom=r.symptom,
            detail=r.detail,
            host=socket.gethostname(),
        )

    def _close(self, inc: Incident, outcome: str) -> Incident:
        inc.outcome = outcome
        inc.ended_at = self.sys.now().isoformat()
        write_incident(self.cfg, inc)
        return inc

    def _restart_budget_left(self) -> bool:
        used = self.state.restarts_within(self.sys.now(), timedelta(hours=1))
        return used < self.cfg.max_restarts_per_hour

    def _recheck(self, check_name: str) -> CheckResult:
        return CHECKS_BY_NAME[check_name](self.sys, self.cfg, self.state.last_restart())

    def _model_auth_due(self) -> bool:
        told = any(s.startswith(_prefixes("model_auth")) for s in self.state.escalations)
        if told or not self.state.model_auth_at:
            return True  # the owner hears that it is fine again as soon as it is
        try:
            ago = self.sys.now() - datetime.fromisoformat(self.state.model_auth_at)
        except (ValueError, TypeError):  # a damaged state file must not stop every round
            return True
        # A clock that was set back must not switch the check off.
        return not timedelta(0) <= ago < timedelta(minutes=self.cfg.model_auth_every_min)

    # ------------------------------------------------------------------ main
    def run_once(self) -> RoundReport:
        report = RoundReport()
        for check in self.checks:
            if check is check_model_auth and not self._model_auth_due():
                continue
            r = check(self.sys, self.cfg, self.state.last_restart())
            if r.check == "gateway":
                self.notifier.gateway_up = r.status in (Status.OK, Status.DEGRADED)
            inc = self._handle(r)
            if check is check_model_auth:
                failed = r.status is Status.FAIL
                self.state.model_auth_at = "" if failed else self.sys.now().isoformat()
            if r.check == "gateway":
                recovered = inc is not None and inc.outcome == "recovered"
                fine = r.status is Status.OK or (r.symptom == "gateway_slow" and inc is None)
                self._gateway_unresolved = not (fine or recovered)
            report.results.append(r)
            if inc is not None:
                report.incidents.append(inc)
        sync_incidents(self.sys, self.cfg, len(report.incidents))
        return report

    def _handle(self, r: CheckResult) -> Incident | None:
        if r.healthy:
            self.state.degraded_streak.pop(r.check, None)
            return self._maybe_resolved(r)

        plan = PLAYBOOK.get(r.symptom)
        if r.status is Status.DEGRADED:
            streak = self.state.degraded_streak.get(r.check, 0) + 1
            self.state.degraded_streak[r.check] = streak
            if plan is None or not plan.act_when_degraded:
                # Nothing to repair: log it once, when it first appears.
                return self._close(self._new_incident(r), "observed") if streak == 1 else None
            if streak < self.cfg.degraded_before_restart and r.check == "gateway":
                return None  # one slow round is noise; act if it repeats
        return self._repair(r, plan)

    def _repair(self, r: CheckResult, plan) -> Incident:
        inc = self._new_incident(r)
        recovered = False
        for step in plan.steps if plan else []:
            if step.restarts_gateway and r.check != "gateway" and self._gateway_unresolved:
                # It may still be booting: another check must not stop it.
                inc.steps.append(
                    StepRecord(step.name, step.tier, False, "Gateway 還沒恢復，先不重啟")
                )
                continue
            if step.restarts_gateway and not self._restart_budget_left():
                inc.steps.append(
                    StepRecord(step.name, step.tier, False, "一小時內已重啟到上限，不再重啟")
                )
                continue
            ok, note = step.run(Ctx(self.sys, self.cfg, self.state))
            inc.steps.append(StepRecord(step.name, step.tier, ok, note))
            if not ok:
                continue
            after = self._recheck(r.check)
            if after.status is Status.OK or (after.healthy and r.check != "gateway"):
                recovered = True
                break
            if after.status is Status.DEGRADED and after.symptom != r.symptom:
                recovered = True  # the original fault is gone; a new one is handled next round
                break

        if recovered:
            self.state.degraded_streak.pop(r.check, None)
            self.state.escalations.pop(r.symptom, None)
            return self._close(inc, "recovered")

        owner = plan.owner_step(self.cfg) if plan else ""
        if not owner:
            return self._close(inc, "observed")
        inc.owner_step = owner
        return self._escalate(inc)

    def _escalate(self, inc: Incident) -> Incident:
        prev = self.state.escalations.get(inc.symptom)
        now = self.sys.now()
        if prev:
            last = datetime.fromisoformat(prev["notified_at"])
            if now - last < timedelta(hours=self.cfg.renotify_hours):
                return self._close(inc, "suppressed")
        tried = "；".join(f"{s.action}（{'成功' if s.ok else '沒用'}）" for s in inc.steps) or "無"
        body = (
            f"狀況：{inc.detail}\n已自動試過：{tried}\n你要做的唯一一步：{inc.owner_step}\n"
            f"事件編號：{inc.id}"
        )
        self.notifier.notify(f"需要你一步：{inc.detail}", body)
        self.state.escalations[inc.symptom] = {"incident": inc.id, "notified_at": now.isoformat()}
        return self._close(inc, "escalated")

    def _maybe_resolved(self, r: CheckResult) -> Incident | None:
        """When a check is healthy again after an escalation, record it and say so once."""
        open_items = [
            (sym, data)
            for sym, data in self.state.escalations.items()
            if PLAYBOOK.get(sym) is not None and sym.startswith(_prefixes(r.check))
        ]
        if not open_items or r.status is Status.STARTING:
            return None
        last: Incident | None = None
        for sym, data in open_items:
            self.state.escalations.pop(sym, None)
            inc = self._new_incident(CheckResult(r.check, r.status, sym, "已恢復正常"))
            inc.steps.append(StepRecord("確認恢復", 0, True, f"接續 {data.get('incident', '')}"))
            self.notifier.notify("已恢復正常", f"{r.check} 已恢復（接續 {data.get('incident')}）")
            last = self._close(inc, "resolved")
        return last


def _prefixes(check_name: str) -> tuple[str, ...]:
    special = {
        "github": ("gh_",),
        "model_auth": ("model_auth", "openclaw_cli"),
    }
    return special.get(check_name, (f"{check_name}_",))
