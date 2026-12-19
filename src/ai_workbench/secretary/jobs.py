"""Create the secretary's OpenClaw automations (morning, evening, weekly brief).

This used to live in install-secretary.ps1, which looked jobs up by name in
PowerShell 5.1 and created duplicates twice on the laptop even with UTF-8
output and JSON matching. Here the lookup is tested Python: names are compared
after Unicode normalisation, every job object anywhere in the JSON counts, and
nothing is created when the list cannot be read.
"""

from __future__ import annotations

import json
import unicodedata

from ai_workbench.doctor.system import System
from ai_workbench.secretary.config import SecretaryConfig

OLD_NAMES = ["祕書：白天檢查"]  # trigger-script job from 0.3.x, stalls the Gateway


def _brief_message(cmd: str, kind: str, ask: str) -> str:
    return (
        f"執行 {cmd} brief --kind {kind} 取得素材，依 AGENTS.md 的祕書規則寫給老闆。{ask} "
        "給出最終回覆之前，先執行素材最後一行的 ack 指令。"
        "素材完全沒有事項時，先 ack 再回覆 NO_REPLY。"
    )


def wanted(cfg: SecretaryConfig) -> list[tuple[str, str, str]]:
    """(name, cron, message) for each job."""
    cmd = cfg.self_command
    return [
        (
            "祕書：晨報",
            "30 8 * * *",
            _brief_message(
                cmd,
                "morning",
                "寫成晨報，不超過 12 行：今天行程、最急的三件事、需要老闆決定的事（附推薦）。",
            ),
        ),
        (
            "祕書：晚間收尾",
            "0 21 * * *",
            _brief_message(
                cmd,
                "evening",
                "寫成晚間收尾，不超過 8 行：今天完成了什麼、還沒完成的承諾、明天第一件事；"
                "逾期的事問老闆要延後還是放掉（附推薦）。",
            ),
        ),
        (
            "祕書：週回顧",
            "0 20 * * 0",
            _brief_message(
                cmd,
                "weekly",
                "寫成週回顧，不超過 12 行：本週完成、拖延最久的承諾、平台出過的問題、"
                "額度使用、下週建議的三件事。",
            ),
        ),
    ]


def _norm(name: str) -> str:
    return unicodedata.normalize("NFKC", name or "").strip()


def _json_part(text: str):
    """Parse the JSON in CLI output that may carry banner lines around it."""
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON in output")
    return json.JSONDecoder().raw_decode(text[min(starts) :])[0]


def _collect(node, out: list[dict]) -> None:
    if isinstance(node, dict):
        if "id" in node and "name" in node:
            out.append(node)
            return
        for v in node.values():
            _collect(v, out)
    elif isinstance(node, list):
        for v in node:
            _collect(v, out)


def list_jobs(system: System, cfg: SecretaryConfig) -> list[dict] | None:
    res = system.run([cfg.openclaw, "automations", "list", "--all", "--json"], 180)
    if res.rc != 0:
        return None
    try:
        data = _json_part(res.out)
    except ValueError:
        return None
    found: list[dict] = []
    _collect(data, found)
    return found


def _cron(job: dict) -> str | None:
    """The job's cron expression if the listing shows one (field name unverified on
    OpenClaw 2026.12; None means unknown and the name alone is used)."""
    for key in ("cron", "schedule", "expr"):
        value = job.get(key)
        if isinstance(value, str):
            return value.strip()
        if isinstance(value, dict):
            found = _cron(value)
            if found is not None:
                return found
    return None


def sync(system: System, cfg: SecretaryConfig, recreate: bool = False) -> tuple[int, list[str]]:
    jobs = list_jobs(system, cfg)
    if jobs is None:
        return 1, ["讀不到現有排程（openclaw automations list 失敗），什麼都沒建立"]
    by_name: dict[str, list[tuple[str, str | None]]] = {}
    for j in jobs:
        by_name.setdefault(_norm(str(j["name"])), []).append((str(j["id"]), _cron(j)))
    log = [f"現有排程 {len(jobs)} 個"]
    code = 0

    def remove(ids: list[str], label: str) -> bool:
        nonlocal code
        ok = True
        for jid in ids:
            if system.run([cfg.openclaw, "automations", "remove", jid], 120).rc == 0:
                log.append(f"已移除{label}：{jid}")
            else:
                code, ok = 1, False
                log.append(f"移除失敗{label}：{jid}")
        return ok

    for old in OLD_NAMES:
        remove([jid for jid, _ in by_name.get(_norm(old), [])], f"舊的 {old}")

    for name, cron, message in wanted(cfg):
        found = by_name.get(_norm(name), [])
        ids = [jid for jid, _ in found]
        # keep one whose schedule matches (unknown counts as matching); the rest go
        keep = next((jid for jid, c in found if c is None or c == cron), None)
        if keep and not recreate:
            if not remove([jid for jid in ids if jid != keep], f"重複的 {name}"):
                continue
            log.append(f"已存在，略過：{name}")
            continue
        if not remove(ids, f" {name}"):
            continue  # adding now would leave two of the same schedule
        res = system.run(
            [
                cfg.openclaw, "automations", "add", "--name", name,
                "--cron", cron, "--tz", cfg.timezone, "--session", "main",
                "--message", message,
            ],
            180,
        )  # fmt: skip
        if res.rc == 0:
            log.append(f"已建立：{name}")
        else:
            code = 1
            log.append(f"建立失敗：{name}")
    return code, log
