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

PRIVATE = "agent:private:"  # nothing general is written into a private conversation
OLD_NAMES = ["祕書：白天檢查"]  # trigger-script job from 0.3.x, stalls the Gateway


def _brief_message(cmd: str, kind: str, ask: str) -> str:
    return (
        f"執行 {cmd} brief --kind {kind} 取得素材，依 AGENTS.md 的祕書規則寫給老闆。{ask} "
        "給出最終回覆之前，先照素材最後一行存好回覆。"
        "素材完全沒有事項時，一樣先執行最後一行（檔案寫「沒有事項」），再回覆 NO_REPLY。"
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


def _schedule(job: dict) -> tuple[str | None, str | None]:
    """(cron expression, time zone) as the listing shows them, or (None, None) when the
    format is not recognised. The laptop's `automations add` printed
    {"schedule": {"kind": "cron", "expr": "30 8 * * *", "tz": "Asia/Taipei"}};
    that `list` uses the same shape is not verified yet."""
    sch = job.get("schedule")
    if isinstance(sch, dict):
        expr, tz = sch.get("expr", sch.get("cron")), sch.get("tz", job.get("tz"))
    elif isinstance(sch, str):
        expr, tz = sch, job.get("tz")
    else:
        expr, tz = job.get("cron"), job.get("tz")
    if not isinstance(expr, str):
        return None, None
    return " ".join(expr.split()), tz if isinstance(tz, str) else None


def _matches(job: dict, cron: str, tz: str) -> bool | None:
    """True or False, or None when the job's schedule cannot be read."""
    expr, jtz = _schedule(job)
    if expr is None:
        return None
    return expr == " ".join(cron.split()) and (jtz is None or jtz == tz)


def _nowhere(added: str) -> str | None:
    """The id of a job just added whose result would reach no chat, or None. OpenClaw says
    where it goes; an answer without that is no reason to undo it."""
    try:
        job = _json_part(added)
        label = job["deliveryPreview"]["label"]
    except (ValueError, KeyError, TypeError):
        return None
    return str(job.get("id")) if label == "announce -> last" else None  # it knows no chat


def sync(system: System, cfg: SecretaryConfig, recreate: bool = False) -> tuple[int, list[str]]:
    chat = cfg.panel_chat_session
    if not isinstance(chat, str) or not chat.startswith("agent:") or chat.startswith(PRIVATE):
        return 1, ["panel_chat_session 要是一般代理的對話，例如 agent:main:main；什麼都沒建立"]
    jobs = list_jobs(system, cfg)
    if jobs is None:
        return 1, ["讀不到現有排程（openclaw automations list 失敗），什麼都沒建立"]
    by_name: dict[str, list[dict]] = {}
    for j in jobs:
        by_name.setdefault(_norm(str(j["name"])), []).append(j)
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
        remove([str(j["id"]) for j in by_name.get(_norm(old), [])], f"舊的 {old}")

    for name, cron, message in wanted(cfg):
        found = by_name.get(_norm(name), [])
        exact = [str(j["id"]) for j in found if _matches(j, cron, cfg.timezone) is True]
        unknown = [str(j["id"]) for j in found if _matches(j, cron, cfg.timezone) is None]
        ids = [str(j["id"]) for j in found]
        # Keep an exact match first; a job whose schedule cannot be read only when no
        # exact one exists (it may be right; deleting it could lose a working job).
        keep = (exact or unknown or [None])[0]
        if keep and not recreate:
            remove([jid for jid in ids if jid != keep], f"重複的 {name}")
            log.append(f"已存在，略過：{name}" + ("" if exact else "（排程格式看不懂，保留）"))
            continue
        # In a session of its own, so its work does not fill the owner's chat; the session key
        # names the chat that gets the result (#157). OpenClaw records that chat only while a
        # job is added, so a job without it cannot be mended with `automations edit`.
        # Add the replacement first, so a failed add never leaves the schedule missing.
        res = system.run(
            [
                cfg.openclaw, "automations", "add", "--name", name,
                "--cron", cron, "--tz", cfg.timezone, "--session", "isolated",
                "--session-key", chat, "--announce",
                "--message", message, "--json",
            ],
            180,
        )  # fmt: skip
        if res.rc != 0:
            code = 1
            log.append(f"建立失敗，舊的保留：{name}")
            continue
        new = _nowhere(res.out)
        if new and not ids:  # nobody chatted yet: a report by push only is better than none
            log.append(f"已建立：{name}（還沒有聊天可貼，聊過一次後執行 jobs --recreate）")
            continue
        if new:
            code = 1
            log.append(f"結果貼不進聊天，舊的保留：{name}")
            remove([new], f"剛建立的 {name}")
            continue
        log.append(f"已建立：{name}")
        if not remove(ids, f"舊的 {name}"):
            # Old one could not go: take the new one back so there are never two.
            now = list_jobs(system, cfg) or []
            new = [str(j["id"]) for j in now if _norm(str(j["name"])) == _norm(name)]
            remove([jid for jid in new if jid not in ids], f"剛建立的 {name}（復原）")
    return code, log


def clear(system: System, cfg: SecretaryConfig) -> tuple[int, list[str]]:
    """Take the three jobs away again, when the owner turned the reports off."""
    found = list_jobs(system, cfg)
    if found is None:
        return 1, ["讀不到現有排程（openclaw automations list 失敗），什麼都沒移除"]
    names = {_norm(name) for name, _, _ in wanted(cfg)}
    code, log = 0, []
    for job in found:
        if _norm(str(job["name"])) not in names:
            continue
        ok = system.run([cfg.openclaw, "automations", "remove", str(job["id"])], 120).rc == 0
        code = code if ok else 1
        log.append(f"{'已移除' if ok else '移除失敗'}：{job['name']}")
    return code, log
