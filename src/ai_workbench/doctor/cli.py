"""Command line: ``python -m ai_workbench.doctor [check|run|watch] --config FILE``.

- ``check``: report only, change nothing (exit 0 when all healthy, 1 otherwise).
- ``run``:   one full round (check, repair, escalate, log).
- ``watch``: ``run`` forever, every ``schedule.interval_s`` seconds.
"""

from __future__ import annotations

import argparse
import os
import sys as _sys
import time
from pathlib import Path

from ai_workbench.doctor.checks import enabled_checks
from ai_workbench.doctor.config import DoctorConfig, load_config
from ai_workbench.doctor.engine import Doctor, RoundReport
from ai_workbench.doctor.playbook import gateway_ready
from ai_workbench.doctor.state import load_state, save_state
from ai_workbench.doctor.system import RealSystem, System

LOCK_STALE_S = 3600


def _lock(cfg: DoctorConfig) -> Path | None:
    """Prevent two rounds at once (for example a manual run during watch)."""
    path = Path(cfg.state_dir) / "doctor.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if time.time() - path.stat().st_mtime > LOCK_STALE_S:
            path.unlink(missing_ok=True)
            return _lock(cfg)
        return None
    os.write(fd, str(os.getpid()).encode())
    os.close(fd)
    return path


def run_round(system: System, cfg: DoctorConfig) -> RoundReport | None:
    lock = _lock(cfg)
    if lock is None:
        return None
    try:
        state_path = Path(cfg.state_dir) / "state.json"
        state = load_state(state_path)
        report = Doctor(system, cfg, state).run_once()
        save_state(state_path, state)
        return report
    finally:
        lock.unlink(missing_ok=True)


def wait_for_boot(system: System, cfg: DoctorConfig) -> None:
    """Give the Gateway's own Startup item time to bring it up before judging it."""
    start = system.monotonic()
    while system.monotonic() - start < cfg.boot_grace_s:
        if gateway_ready(system, cfg):
            return
        system.sleep(10)


def _print(report: RoundReport) -> None:
    for r in report.results:
        took = f" ({r.elapsed_s:.1f}s)" if r.elapsed_s is not None else ""
        print(f"{r.status.value:9} {r.check:11} {r.detail}{took}")
    for inc in report.incidents:
        print(f"  -> {inc.id} {inc.symptom}: {inc.outcome}")
        if inc.owner_step:
            print(f"     你要做的唯一一步：{inc.owner_step}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ai_workbench.doctor")
    parser.add_argument("mode", choices=["check", "run", "watch"], nargs="?", default="run")
    parser.add_argument("--config", help="doctor.toml path")
    args = parser.parse_args(argv)
    cfg = load_config(args.config)
    system = RealSystem()

    if args.mode == "check":
        report = RoundReport()
        for check in enabled_checks(cfg):
            report.results.append(check(system, cfg, None))
        _print(report)
        return 0 if report.all_healthy else 1

    if args.mode == "run":
        report = run_round(system, cfg)
        if report is None:
            print("另一輪檢查正在進行，這次略過")
            return 0
        _print(report)
        return 0 if report.all_healthy else 1

    try:
        wait_for_boot(system, cfg)
    except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
        print(f"doctor boot wait failed: {exc!r}", file=_sys.stderr)
    while True:  # watch
        try:
            run_round(system, cfg)
        except Exception as exc:  # noqa: BLE001 - the watcher itself must never die
            print(f"doctor round failed: {exc!r}", file=_sys.stderr)
        time.sleep(cfg.interval_s)


if __name__ == "__main__":
    raise SystemExit(main())
