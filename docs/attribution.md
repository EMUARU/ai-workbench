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
| Claude、Muse 方案額度 | 官方只給一個總數。平台記下自己什麼時候在用（`ledger/platform-activity.jsonl`）；兩次讀數之間總量上升時，平台沒在跑 → 一定是你；平台在跑 → 算平台（可能夾帶你同時用的） | **估計**，給上下界：「你自己至少 X%、平台最多 Y%、分不出 Z%」 |

讀數越密（尤其平台工作前後各讀一次），估計越準。活動紀錄有讀不懂的行時，「你自己至少」歸零、全算成分不出，不會假裝確定。還沒開始記錄平台活動時，總表直接說分不出來，而不是把全部算成你的。

## 平台活動怎麼記

- **OpenClaw 對話**：祕書背景程式每次檢查（預設 30 分鐘）跑 `openclaw sessions --all-agents --json`，哪個對話的 token 數比上次多，就記「這段時間平台在用這家」。第一次只記基準。設定 `[quota] platform_activity_poll = true`（預設開）。
- **OpenClaw 以外的平台工作**（團隊模式在 worktree 跑 Claude Code／Codex）：用包裝指令跑，結束時自動記一筆，失敗也記：

  ```
  python -m ai_workbench.router.attribution run claude --task T-12 -- claude -p "..."
  ```

- 事後補記：`attribution log claude --start 2026-12-12T10:00+08:00 --end 2026-12-12T10:40+08:00 --task T-12`

## 付費 API 帳單匯入

1. Anthropic：Console 先設 organization，建一個平台專用 workspace，平台的金鑰放在那裡。用 Admin API 金鑰抓 `GET /v1/organizations/cost_report?group_by[]=workspace_id`（金額是**美分**字串）。
2. OpenAI：平台用專用 project。抓 `GET /v1/organization/costs?group_by=project_id`（`amount.value` 是美元）。
3. 匯入（同一個月重匯會取代上次匯入的列，手記的列不動）：

   ```
   python -m ai_workbench.router.attribution --ledger <…>/quota-daily.csv \
     import-costs cost.json --vendor anthropic --platform-id <平台 workspace id>
   ```

Admin 金鑰只放筆電，不進任何 repo。

## 已驗證與未驗證

| 項目 | 狀態 | 證據 |
| --- | --- | --- |
| 區間分類（閒置＝你、忙碌＝平台上界、首筆前＝分不出）、重置後重新計算、別家活動不算、身分不明的活動算平台 | 已測 | `tests/test_attribution.py` |
| ChatGPT `app` 讀數：同一週才用、大於總量時不採信 | 已測 | 同上 |
| 活動紀錄壞行 → 不再宣稱「一定是你」 | 已測 | 同上 |
| `run` 包裝在指令失敗時仍記錄 | 已測 | 同上 |
| 帳單格式（Anthropic 美分字串依 workspace；OpenAI 美元依 project）、非美元或 NaN 一律報錯、重匯只取代自動列 | 已測 | 同上；欄位依官方 API 參考文件（Anthropic Cost Report、OpenAI Costs） |
| 祕書輪詢 OpenClaw 對話、第一次只記基準、指令失敗不記 | 已測（假資料） | 同上 |
| `openclaw sessions --json` 真的有 `totalTokens` 與供應商欄位 | **部分**：`totalTokens` 見 OpenClaw 文件（session schema）；供應商欄位名稱沒文件，程式容許多種寫法，認不出就記成「不明」（算平台） | 要在筆電看一次真實輸出 |
| ChatGPT Usage 頁顯示的 OpenClaw 用量是「占整週方案的百分比」 | **未驗證**：OpenClaw 文件說那頁看得到 OpenClaw 用量、上限以整週方案百分比設定；顯示單位沒寫 | 草打開那頁看一次 |
| Anthropic Cost Report 是舊版端點 | 已核對：官方標為 legacy、仍可用；新版是 `/v1/organizations/analytics/cost`，等真的要用 API 時再換 | 官方 API 參考 |
