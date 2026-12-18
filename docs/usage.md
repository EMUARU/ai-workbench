# 用量帳本：讀數從哪裡來

`secretary usage` 回答「整個服務用了多少」。讀數有兩種來源：

| 來源 | 哪幾家 | 怎麼進帳本 |
| --- | --- | --- |
| `openclaw status --usage --json` | 目前只有 ChatGPT | 祕書背景每小時自動讀（`usage_refresh_min`） |
| 手動（截圖、Claude 用量卡） | Claude、Muse | `secretary usage quota <家> <視窗> <百分比> --reset <ISO>` |

每次自動讀取的結果寫在 `state_dir/usage-refresh.txt`，總表最後一行會帶出來。OpenClaw 沒回報某一家時，這一行會寫出是哪一家、為什麼，不再默默略過。

## 為什麼 OpenClaw 讀不到 Claude

查 OpenClaw 2026.12.8 的原始碼（`extensions/anthropic/claude-usage.ts` 與 usage 的認證解析）得到的規則：

1. Claude 的用量只能從 `api.anthropic.com/api/oauth/usage` 讀，需要帶 `user:profile` 範圍的 OAuth token。
2. **setup-token 登入**（`claude setup-token` 產生的長效 token）只有推論範圍，OpenClaw 不會拿它去讀用量。
3. 這時 OpenClaw 只會試兩條備援：環境變數 `CLAUDE_AI_SESSION_KEY`（claude.ai 網頁登入的 cookie），或已設定 `claude-cli` 後端且本機 Claude Code 用 claude.ai 帳號登入（讀 `~/.claude/.credentials.json`）。
4. 兩條都沒有時，Anthropic 這一家**整個不出現在 JSON 裡**，沒有錯誤訊息。

2026-12-12 筆電上的帳本正是這樣：ChatGPT 每小時都有讀數，Claude 最後一筆是 12/11 手動記的用量卡。

## 三種補法

| 做法 | 要做什麼 | 優點 | 缺點 |
| --- | --- | --- | --- |
| A. 改用 Claude Code 登入（建議） | 筆電裝**新版** Claude Code（2.1.97 太舊，OpenClaw 讀不到；2.1.346 可以），用 Pro 帳號登入（`claude` 跟著瀏覽器登入）。再讓 OpenClaw 的 Anthropic 走 `claude-cli` 執行方式（`agentRuntime` 設成 `claude-cli`，見 CLI backends 文件）。Gateway 執行中時 `openclaw models auth login --method cli` 會被拒絕，所以用設定的方式。**不要加 `--set-default`**：它會把 OpenClaw 的主模型換成 Claude，用掉 Pro 週額度 | 用量自動讀；第 2 週的團隊模式（ACP 叫 Claude Code）本來就要裝 | 要在筆電上做一次，約 10 分鐘 |
| B. 設 `CLAUDE_AI_SESSION_KEY` | 從瀏覽器複製 claude.ai 的 `sessionKey` cookie，設成 Gateway 的環境變數 | 不用裝東西 | cookie 等於整個帳號的登入，外洩風險高；過期要重抓 |
| C. 維持手動 | 每晚看 claude.ai 設定 → 用量，用 `secretary usage quota claude weekly <百分比> --reset <重置時間>` 記；並把祕書設定 `[quota] usage_live_providers` 改成 `["chatgpt"]`，每小時就不會一直提醒 | 什麼都不用改 | 讀數最多舊一天 |

### 登入過幾小時就失效

Claude Code 的存取憑證約 8 小時到期。OpenClaw 只拿來讀用量，不會換新；它每 6 小時更新模型清單時會短暫啟動 `claude` 再關掉，如果剛好在換新途中，登入可能整個失效（2026-12-13 筆電上留下了沒有釋放的換新鎖，時間和這個動作只差 2 秒；這是推論，不是直接證據）。和重開機無關。

設 `[quota] claude_login_renew = true` 後，祕書背景程式會在到期前約 4 分鐘自己啟動 `claude` 換新，等它寫完才結束，不呼叫模型；讀用量會等換新做完。關機剛好碰上換新的那幾秒仍可能中斷。結果記在 `state_dir/claude-login.log`，不含憑證內容。已經失效的登入救不回來，要先跑一次 `claude auth login`。

不論哪種，跨家分派規則（`python -m ai_workbench.router`，`docs/router.md`）在 Claude 每週讀數超過 24 小時、已過重置時間或不明時，都**不會自動派工給 Claude**。

## 已驗證與未驗證

| 項目 | 狀態 |
| --- | --- |
| 只有 setup-token 時，`providers` 是空陣列、沒有錯誤 | 已在乾淨安裝的 OpenClaw 2026.12.8 實跑（測試 `test_real_openclaw_output_with_setup_token_names_the_gap`） |
| 設了失效的 claude.ai session 時會帶 `error` | 已實跑（`test_real_openclaw_error_is_passed_through`） |
| `--set-default` 會改主模型 | 已核對 OpenClaw 文件 `cli/models.md`：「apply the provider's recommended default model」 |
| 做法 A 之後 OpenClaw 真的讀得到 Claude 用量 | **已在筆電實跑**（2026-12-13，OpenClaw 2026.12.10、Claude Code 2.1.346）：`status --usage --json` 回報 Claude 5 小時與每週兩個窗口，帳本已自動寫入 |
| 舊版 Claude Code 讀不到、Gateway 執行中不能用 `--method cli` 登入 | 筆電實測發現 |

參考：[OpenClaw usage tracking](https://docs.openclaw.ai/concepts/usage-tracking)、[CLI backends](https://docs.openclaw.ai/gateway/cli-backends)。
