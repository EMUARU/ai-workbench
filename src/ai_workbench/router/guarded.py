"""Opt-in guarded runner for this repository; not an OpenClaw global hook."""

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path

from ai_workbench.router.policy import can_auto_dispatch


def dispatch(task, model, provider, refresh, execute, events: Path, *, billing_mode="subscription"):
    """refresh returns (used_pct, timezone-aware read_at), or raises on failure.

    Claude API is intentionally denied until a separate, verified credential
    integration exists. Callers must not pass secrets in task/model labels.
    """
    task_id = uuid.uuid4().hex

    def event(phase, result):
        events.parent.mkdir(parents=True, exist_ok=True)
        with events.open("a", encoding="utf-8") as stream:
            stream.write(
                json.dumps(
                    dict(
                        time=datetime.now(UTC).isoformat(),
                        task_id=task_id,
                        task=task,
                        model=model,
                        phase=phase,
                        result=result,
                        quota_consumed="未知",
                    ),
                    ensure_ascii=False,
                )
                + "\n"
            )

    event("start", "待驗證")
    try:
        if provider == "claude" and billing_mode != "subscription":
            raise PermissionError("Claude API workspace/key attribution not verified")
        used, read_at = refresh()
        if not can_auto_dispatch(used, read_at=read_at, refreshed_for_dispatch=True):
            raise PermissionError("fresh quota gate denied dispatch")
        result = execute()
    except BaseException:
        event("end", "失敗")
        raise
    event("end", "完成")
    return result
