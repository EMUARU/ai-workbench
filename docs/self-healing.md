# 自我修復（doctor）

平台壞掉時自己修。真的修不好，才告訴主人**唯一一步**要做什麼。

## 怎麼運作

背景程式每 5 分鐘檢查一輪：

| 檢查 | 看什麼 | 判斷 |
| --- | --- | --- |
| Gateway | `/healthz`（活著）、`/readyz`（可以收訊息）、回應時間 | 連不上＝沒在跑；20 秒沒回＝卡住；超過 5 秒＝變慢；重啟後 3 分鐘內＝啟動中，不算故障；剛登入時最多先等 15 分鐘（`boot_grace_s`），讓開機啟動項自己跑完 |
| Tailscale | `tailscale status`、`tailscale serve status` | 沒連線、登入過期、手機網址不見 |
| 模型登入 | `openclaw models status --json`（不呼叫模型、不花額度） | 只有登入資料真的失效（`refresh_failed`、`expired`、`missing`），而且同一家沒有其他可用的登入，才請主人重新登入；快到期、執行路線不可用、讀不懂輸出都只記錄。這項一次要約 30 秒，每輪都查會佔掉約 9% 的時間（30 ÷ 330 秒）、拖慢聊天，所以正常時 2 小時查一次（`model_auth_every_min`），佔 0.4%；壞掉時每輪都查，修好後 5 分鐘內知道。代價：登入失效最晚 2 小時後才發現 |
| GitHub | `gh auth status` | 程式不見、登入失效、暫時連不上 |
| 祕書背景程序 | 它活著時一直握著的檔案鎖（`secretary_config` 有設才檢查） | 鎖沒人握＝已經結束，不論原因 |
| 技能 | 每個裝好的技能的內容指紋（`skill_dirs`、`skills_home` 有設才檢查，[skills.md](skills.md)） | 沒讀過、讀過之後又被改過：移到待讀區變成草稿，不刪；移不走才通知 |
| 磁碟 | 各磁碟剩餘空間 | 少於 10 GB 偏低、少於 3 GB 不足 |

## 分級處理

1. **第 1 級：重啟。** Gateway 卡住、沒在跑、連續兩輪變慢或沒就緒時重啟。重啟後一直等到 `/readyz` 真的就緒才算好，所以不會再出現重啟後訊息被退回（"Gateway asked us to retry"）卻當作已修好的情況。
   祕書背景程序不在時重新啟動，並確認它握住鎖、5 秒後還在。啟動失敗就通知主人（同一件事 6 小時內只說一次），之後仍會再試，但任何一小時內最多啟動 3 次。它每次都起得來、卻一直又死掉時，第 4 次起也會通知主人。
2. **第 2 級：已知修法。** `openclaw doctor --fix` 後再重啟（預設關閉：它會先停 Gateway，在筆電上曾 20 分鐘跑不完；`allow_doctor_fix = true` 才會做）、`tailscale up`、用 winget 裝回 `gh`、清理 OpenClaw 舊暫存檔。
3. **第 3 級：通知主人。** 說明壞在哪、自動試過什麼、主人要做的唯一一步。同一個問題 6 小時內只提醒一次；主人修好後會再說一聲「已恢復」。

安全限制：

- 一小時最多重啟 3 次，超過就不再重啟，直接通知，避免無限重啟。
- 需要登入、付錢或對外的動作（重新登入 ChatGPT、Tailscale、GitHub）**一律不自動做**，只通知。
- 只清設定裡列出的暫存資料夾，而且只清超過 1 天的檔案。

**看不到的情況：** 鎖放在祕書的 `state_dir`，所以改了 `state_dir` 要馬上重啟祕書，否則 doctor 看不到舊的那個、會多開一個。祕書還活著但卡住不動時，鎖還在，doctor 不會發現。doctor 自己死掉時沒有人重啟它，要等下次登入。要刻意停掉祕書，先把 `doctor.toml` 的 `secretary_config` 拿掉並重啟 doctor，否則 5 分鐘內會被重新啟動。

## 通知管道

| 情況 | 管道 |
| --- | --- |
| Gateway 正常 | 送進 OpenClaw 主對話（`openclaw system event --mode now`，訊息壓成一行，避免 `openclaw.cmd` 截斷參數），手機上看得到 |
| 一律同時 | Windows 通知、`doctor-state\owner-actions.md` |

## 事件紀錄

每次事件寫一行 JSON 到私有資料 repo 的 `incidents/YYYY-MM.jsonl`：時間、哪個檢查、症狀、試過的步驟和結果、最後結果（`recovered` 自己修好／`escalated` 已通知主人／`suppressed` 已通知過／`resolved` 主人修好了／`observed` 只記錄）。預設只在本機 commit；要不要自動推送由設定 `incident_git_push` 決定。

## 安裝（筆電）

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\install-doctor.ps1 `
  -RepoDir D:\AI_Workbench\ai-workbench `
  -Config  D:\AI_Workbench\ai-workbench-data\config\doctor.toml
```

需要 Python 3.12 以上。設定範本在 `config/templates/doctor.example.toml`，真正的設定放私有 repo。移除：`scripts\windows\uninstall-doctor.ps1`。

手動指令：

```powershell
python -m ai_workbench.doctor check --config <設定檔>   # 只看狀態，不動任何東西
python -m ai_workbench.doctor run   --config <設定檔>   # 跑一輪（含修復）
```

## 新增一種故障的修法

1. 在 `checks.py` 讓檢查回傳新的 `symptom`。
2. 在 `playbook.py` 的 `PLAYBOOK` 加上步驟和「主人要做的唯一一步」。
3. 在 `tests/test_doctor.py` 用 `FakeSystem` 加測試。
