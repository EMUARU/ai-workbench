# 誰用的：你自己直接用 vs 平台用

草的需求（2026-12-12）：「API 要能分清我用的還是他用的」。
**你自己**＝你直接在 ChatGPT／Claude App、Claude Code、Console 等用掉的；**平台**＝OpenClaw 與它派出去的工作用掉的。

用量總表（`secretary usage`）多一段「誰用的」，也可以單獨看：

```
python -m ai_workbench.router.attribution --ledger <私有 repo>/ledger/quota-daily.csv split
```

## 三種來源，準確度不同

| 來源 | 怎麼分 | 準確度 |
| --- | --- | --- |
| 付費 API（Claude API、OpenAI API、之後的付費通道） | 平台用**自己的** workspace（Anthropic）／project 或金鑰（OpenAI）。匯入官方帳單時依這個 id 分到 `scope = platform` 或 `personal` | **精確**（官方帳單） |
| ChatGPT 方案額度 | OpenClaw 用「Sign in with ChatGPT」登入時是獨立的 App。ChatGPT 設定 → Usage 看得到 OpenClaw 用了多少；記成 `app` 窗口，你自己 = 每週總量 − `app` | **精確**（OpenAI 自己的數字），但要人看或截圖 |
| Claude、Muse 方案額度 | 官方只給一個總數。平台記下兩件事（`ledger/platform-activity.jsonl`）：**哪段時間有在記錄**（coverage）、**哪段時間在用哪家**（activity）。兩次讀數之間總量上升時：有在記錄且平台沒在跑 → 一定是你；平台在跑 → 算平台（可能夾帶你同時用的）；沒在記錄 → 分不出 | **估計**，給上下界：「你自己至少 X%、平台最多 Y%、分不出 Z%」 |

為了讓「你自己至少」真的是下限：

- 沒在記錄的時段（祕書沒開、記錄剛開始之前）一律算分不出，不算你的。
- 平台活動前後各加寬（前 2 分鐘、後 15 分鐘），因為讀數只記到分鐘、供應商回報可能晚一點。
- 5 分鐘內的多筆讀數（例如手記 31、OpenClaw 讀 30）合成一筆、取高的；同一窗口內小幅下降當成誤差，不當成重置。
- 新窗口從帳本記的重置時間開始算；沒有重置時間時，掉超過 10 點才當成重置，而且重置後第一筆的量算分不出。最新讀數的重置時間已過時，直接說現在用量不明。
- 認不出是哪家的平台活動記成「不明」，對每一家都算平台。活動紀錄有讀不懂的行時，「你自己至少」歸零。
- ChatGPT 的分 App 讀數要和每週總量在 30 分鐘內一起記才算精確，否則改用估計。

讀數越密（尤其平台工作前後各讀一次），估計越準。

## 平台活動怎麼記

- **OpenClaw 對話**：祕書背景程式每次檢查（預設 30 分鐘）跑 `openclaw sessions --all-agents --json`。哪個對話的 token 數有變（變多、被壓縮變少）、新出現或消失，就記「這段時間平台在用這家」，同時記下這段時間有在記錄。第一次只記基準。指令失敗時不記，下次成功時一起補上那段。設定 `[quota] platform_activity_poll = true`（預設開）。
- **OpenClaw 以外的平台工作**（團隊模式在 worktree 跑 Claude Code／Codex）：用包裝指令跑，結束時自動記一筆，失敗也記：

  ```
  set AI_WORKBENCH_LEDGER=D:\…\ai-workbench-data\ledger\quota-daily.csv   （設一次，任何資料夾都能用）
  python -m ai_workbench.router.attribution run claude --task T-12 -- claude -p "..."
  ```

  供應商只能是 `chatgpt`、`claude`、`muse`。記錄失敗不會吃掉工作本身的結束碼。
- 事後補記（時間一定要帶時區）：`attribution log claude --start 2026-12-12T10:00+08:00 --end 2026-12-12T10:40+08:00 --task T-12`

## 付費 API 帳單匯入

1. Anthropic：Console 先設 organization，建一個平台專用 workspace，平台的金鑰放在那裡。用 Admin API 金鑰抓 `GET /v1/organizations/cost_report?group_by[]=workspace_id`（金額是**美分**字串）。
2. OpenAI：平台用專用 project。抓 `GET /v1/organization/costs?group_by=project_id`（`amount.value` 是美元）。
3. 匯入。每天的金額存在 `ledger/<vendor>-api-costs.json`，同一天重匯會取代、不會重複；先匯 1–10 號再匯 11–20 號兩段都留著。帳單有下一頁（`has_more`）時會拒絕，要先抓完整。月份依 UTC 日期（月底最後 8 小時會算到上個月，金額很小時可忽略）。手記的列、其他欄位都不動：

   ```
   python -m ai_workbench.router.attribution --ledger <…>/quota-daily.csv \
     import-costs cost.json --vendor anthropic --platform-id <平台 workspace id>
   ```

Admin 金鑰只放筆電，不進任何 repo。

## 已驗證與未驗證

| 項目 | 狀態 | 證據 |
| --- | --- | --- |
| 區間分類（有記錄且閒置＝你、忙碌＝平台上界、沒記錄＝分不出）、重置時間與大幅下降、小幅下降與同時讀數不誤判、回報延遲的加寬、別家活動不算、身分不明的活動算平台 | 已測 | `tests/test_attribution.py`；獨立審查找到的 14 點（6 個會高估「你自己」）都有對應測試 |
| ChatGPT `app` 讀數：同一週才用、大於總量時不採信 | 已測 | 同上 |
| 活動紀錄壞行 → 不再宣稱「一定是你」 | 已測 | 同上 |
| `run` 包裝在指令失敗時仍記錄 | 已測 | 同上 |
| 帳單格式（Anthropic 美分字串依 workspace；OpenAI 美元依 project 或金鑰）、非美元／NaN／分頁未抓完一律報錯、分段匯入依日合併、保留其他欄位 | 已測 | 同上；欄位依官方 API 參考文件（Anthropic Cost Report、OpenAI Costs） |
| 祕書輪詢 OpenClaw 對話：第一次只記基準、token 有變／新出現／消失都算、指令失敗時下次補上 | 已測（假資料） | 同上 |
| 供應商回報延遲多久 | **未量**：先用 15 分鐘的加寬，筆電上跑一次平台工作、每分鐘讀一次額度就能量出來 | — |
| `openclaw sessions --json` 真的有 `totalTokens` 與供應商欄位 | **部分**：`totalTokens` 見 OpenClaw 文件（session schema）；供應商欄位名稱沒文件，程式容許多種寫法，認不出就記成「不明」（算平台） | 要在筆電看一次真實輸出 |
| ChatGPT Usage 頁顯示的 OpenClaw 用量是「占整週方案的百分比」 | **未驗證**：OpenClaw 文件說那頁看得到 OpenClaw 用量、上限以整週方案百分比設定；顯示單位沒寫 | 草打開那頁看一次 |
| Anthropic Cost Report 是舊版端點 | 已核對：官方標為 legacy、仍可用；新版是 `/v1/organizations/analytics/cost`，等真的要用 API 時再換 | 官方 API 參考 |
