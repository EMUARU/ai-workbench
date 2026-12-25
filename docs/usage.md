# 用量帳本：讀數從哪裡來

`secretary usage` 回答「整個服務用了多少」。讀數有兩種來源：

| 來源 | 哪幾家 | 怎麼進帳本 |
| --- | --- | --- |
| `openclaw status --usage --json` | 目前只有 ChatGPT | 祕書背景每半小時自動讀（`usage_refresh_min`） |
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

設 `[quota] claude_login_renew = true` 後，祕書背景程式會在到期前約 4 分鐘自己啟動 `claude` 換新，等它寫完才結束，不呼叫模型；讀用量會等換新做完。關機剛好碰上換新的那幾秒仍可能中斷。結果記在 `state_dir/claude-login.log`，不含憑證內容。已經失效的登入救不回來，要先跑一次 `claude auth login`。Claude Code 2.1.352 起修正了「別的程式在換新途中關掉它就被登出」的錯誤，請更新到這版以後。

登入本身大約一個月到期，換新延長不了（[官方文件](https://code.claude.com/docs/en/authentication)）。祕書會在最早可能到期日的前 3 天開始，每天推播一次（避開安靜時段，需要開 ntfy）；登入已失效時也會每天提醒一次。在筆電跑一次 `scripts\windows\ai-relogin.ps1 -Install -Python <python.exe> -Config <secretary.toml>`，桌面就有「重新登入 AI」捷徑，點兩下、選哪一家、在瀏覽器按同意即可。

其他三家沒有公布到期日：OpenClaw 的 ChatGPT 登入和 Codex 會自己換新；Muse 沒有寫能撐多久。所以祕書每小時讀用量時順便檢查，原本正常的登入連續 3 次檢查失敗，就每天推播提醒一次（`state_dir/sign-ins.json`）。網路斷線、逾時不算失敗。

不論哪種，跨家分派規則（`python -m ai_workbench.router`，`docs/router.md`）在 Claude 每週讀數超過 24 小時、已過重置時間或不明時，都**不會自動派工給 Claude**。

## 已驗證與未驗證

| 項目 | 狀態 |
| --- | --- |
| 只有 setup-token 時，`providers` 是空陣列、沒有錯誤 | 已在乾淨安裝的 OpenClaw 2026.12.8 實跑（測試 `test_real_openclaw_output_with_setup_token_names_the_gap`） |
| 設了失效的 claude.ai session 時會帶 `error` | 已實跑（`test_real_openclaw_error_is_passed_through`） |
| `--set-default` 會改主模型 | 已核對 OpenClaw 文件 `cli/models.md`：「apply the provider's recommended default model」 |
| 做法 A 之後 OpenClaw 真的讀得到 Claude 用量 | **已在筆電實跑**（2026-12-13，OpenClaw 2026.12.10、Claude Code 2.1.346）：`status --usage --json` 回報 Claude 5 小時與每週兩個窗口，帳本已自動寫入 |
| 舊版 Claude Code 讀不到、Gateway 執行中不能用 `--method cli` 登入 | 筆電實測發現 |

## OpenUsage 的讀法能不能搬（#79）

[OpenUsage](https://github.com/robinebers/openusage)（MIT，macOS 的 Swift 程式）讀很多家的用量。2026-12-19 讀了它 `70dead3`（2026-12-18）的原始碼，只看我們有訂閱的三家。只讀原始碼，沒有登入、沒有實際呼叫。

| 家 | OpenUsage 怎麼讀 | 結論 | 理由 |
| --- | --- | --- | --- |
| Claude | 自己做一次瀏覽器 OAuth 登入，用的是 **Claude Code 的 client ID**，User-Agent 也假裝成 Claude Code，再讀 `api.anthropic.com/api/oauth/usage` | **不搬** | 我們用做法 A（OpenClaw 經 Claude Code 登入）已經在筆電讀到（2026-12-13）。冒用別家程式的身分很脆弱，被擋時連 Claude Code 也可能一起受影響 |
| ChatGPT／Codex | 用 Codex 的 OAuth 登入，讀 `chatgpt.com/backend-api/wham/usage`（帶 `ChatGPT-Account-Id`） | **不搬** | OpenClaw 已經每小時讀到；只記下端點，OpenClaw 失效時當備案 |
| Muse | 用 Muse CLI 的公開 client 做裝置登入（拿到 `dca:` token，沒有 refresh token），`POST api.meta.ai/muse-code/key`，讀回應裡的 `subs_usage.window` 與 `subs_usage.weekly`（`used_percent`、`resets_at`） | **值得搬，但要先在筆電確認**（#65） | 這是純 HTTPS，Windows 也能做。我們的 `muse usage` 是 `credential_rejected`，這條路可能繞過去。要先確認 Muse CLI 的 token 存在筆電哪裡、能不能直接用 |

**2026-12-20 更新（#65）：不用搬。** 重新登入後，官方的 `muse usage --json`（Muse CLI 1.5.1）直接給 5 小時與每週的 `usedPercent`、`resetsAtMs`，不啟動模型，也不會輸出金鑰，所以祕書每小時改讀它。新的 5 小時視窗還沒用過時，Muse 不給任何數字（`server_sent_no_usage`），帳本記為不明，不當成 0%。

### 搬 Muse 時一定要守的兩件事

1. **回應裡有整組 Model API 金鑰。** OpenUsage 的解碼結構故意沒有金鑰欄位。我們的讀取也只能取出 `is_subs_active`、`subs_tier_name`、`subs_usage`，原始回應不得寫進 log、帳本或錯誤訊息（AGENTS.md「安全」）。
2. **沒有讀數不是 0%。** OpenUsage 在 Muse 沒回 `subs_usage`（方案還沒用過、5 小時窗口閒置）時，沿用上次的值，沒見過的窗口就當 0%。這違反 ADR 0003（不明就不派）和 ADR 0018「沒有讀數是不可用，不是零」。我們搬的時候，缺的窗口要記成不明，分派規則就不會把工作派給 Muse。

### 讀取次數的上限

OpenUsage 的註解寫：Anthropic 的用量端點每個帳號大約**每小時 30 次**，和 Claude Code 自己以及其他監看程式共用；被 429 擋時會罰最多一小時。這是 OpenUsage 作者的觀察，Anthropic 沒有公開文件，所以列為未驗證。

設每小時讀取次數：我們 r₁ = 60 / `usage_refresh_min`，Claude Code 自己 r₂，其他監看程式 r₃。不被擋的條件是 r₁ + r₂ + r₃ ≤ 30。預設 `usage_refresh_min = 30`，所以 r₁ ≤ 2，只要 Claude Code 和其他程式合計 ≤ 28 次就不會因為我們被擋。換算成設定的下限：`usage_refresh_min ≥ 60 / (30 − r₂ − r₃)` 分鐘。例如 Orca 的用量追蹤也開著、每 5 分鐘讀一次（r₃ = 12），r₂ 未知，取 10，則 `usage_refresh_min` 不能小於 60 / 8 = 7.5 分鐘。所以 ADR 0018 規定用 Orca 時關掉它的 OAuth 輪詢。

### 未驗證

- Muse CLI 在筆電的 token 位置與格式，以及 `muse-code/key` 是否接受它（#65，要筆電）。
- 每小時 30 次的上限與 429 罰時（只有 OpenUsage 的註解）。
- `wham/usage` 回應格式在 Plus 方案下是否與 OpenUsage 的解析一致。

## 額度到底讀不讀得到（2026-12 實測，#79）

ADR 0017 排在一月的研究，提前做完。數字來自筆電帳本 2026-12-13 到 12-22 的自動讀數；一次「讀取」是同一輪讀所有廠商，手動記的讀數和電腦關著的時間不算。

| 家 | 讀得到嗎 | 用什麼讀 | 條款 |
| --- | --- | --- | --- |
| ChatGPT／Codex | **讀得穩**：最近 3 天 69 次讀到 68 次 | OpenClaw 用 ChatGPT 登入讀 | OpenAI 官方把 OpenClaw 列為[可以用 ChatGPT 方案的程式](https://help.openai.com/articles/20001542)；讀剩餘額度這件事本身沒有寫 |
| Claude | **登入有效時讀得穩**：12-20 重新登入後 46 次全部讀到；12-13 到 12-20 登入失效，一次都沒有 | 目前是 OpenClaw 拿 Claude Code 的登入去讀沒有公開文件的端點 | [官方條款](https://code.claude.com/docs/en/legal-and-compliance)：訂閱登入是給 Claude Code 和 Anthropic 自己的程式用的，所以這個讀法是灰色地帶。官方 CLI 自己有[結構化的用量報告](https://code.claude.com/docs/en/agent-sdk/typescript#sdkusagereport)（標為實驗性），筆電實測不花模型回合、數字和 OpenClaw 一致，OpenClaw 讀不到時改用它（見下） |
| Muse | **讀不穩**：最近 3 天 69 次只讀到 5 次 | 官方 `muse usage --json` | [官方文件](https://dev.meta.ai/docs/muse-code/subscriptions.md)寫明可以用這個指令看用量，不啟動模型。沒寫能不能定時跑 |
| Gemini（沒訂閱） | 沒有測 | `agy usage --json` | **不要定時讀**：[Google 論壇的回覆](https://discuss.ai.google.dev/t/policy-clarification-using-agy-p-usage-output-format-json-for-a-personal-local-dashboard-google-ai-pro/203369)說個人方案不支援程式輪詢（回覆者沒有標示是不是 Google 員工） |

結論：現在可靠的有 ChatGPT 和 Claude 兩家，不可靠的只有 Muse 一家，沒有碰到「兩家讀不到」的停止規則。但 Claude 登入一失效就會碰到，所以規則寫進程式，自動判斷（[router.md](router.md)「讀不穩時只給建議」）。Claude 登入失效的那幾天還在 3 天的統計裡，所以更新後最多幾天內會先「只給建議」，之後自動恢復。

### OpenClaw 讀不到 Claude 時

祕書改跑官方 CLI：`claude -p /usage --safe-mode --no-session-persistence --output-format stream-json --verbose`，取 `usage_report` 裡的 `session`（5 小時）與 `weekly_all`（每週）。

- 只在 OpenClaw 沒給 Claude 讀數時才跑，所以平常不會多一次讀取。
- 2026-12-22 在筆電（Claude Code 2.1.353）跑過這個指令：回合數 0、花費 0、token 0。同一天不含 `--safe-mode`、`--no-session-persistence` 的版本，數字和 OpenClaw 一致。這兩個選項是為了不啟動 hook 和 MCP 伺服器。
- 不要從 Git Bash 手動跑：它會把 `/usage` 改成路徑，變成一般提問，會花額度。祕書不經過 shell，沒有這個問題。
- 萬一哪一版把 `/usage` 當成提問，輸出的回合數會大於 0：那次記為不明，並停一天不再試。超過 45 秒逾時時看不到輸出，也當成可能用掉回合，一樣停一天。
- 用滿的視窗一定留下數字，免得變成不明而照樣派工：報告寫超過 100 記成 100；沒給重置時間但已到停派的程度（5 小時 95%、每週 100%）也照記。沒用滿又沒給重置時間的仍記為不明。
- 報告格式標為實驗性，改了就會讀不到，記為不明，不會當成 0%。

### Muse 為什麼讀不穩

5 小時視窗一結束、還沒再用過時，Muse 連**每週**的數字也不給。12-20 就是這樣：12:13（UTC）5 小時視窗結束，12:37 起兩個數字都沒有，而每週視窗到隔天 00:00 才重置。所以「先讀到額度才派工」和「用過才有額度可讀」互相卡住：平台不會自己派工作給閒著的 Muse。這是刻意的（ADR 0003），主人直接要 Muse 做事不受影響。

### 每小時有幾分鐘沒有讀數

祕書每 I 分鐘醒一次，每輪工作 w 分鐘，距上次讀取滿 R 分鐘才再讀，所以兩次讀數相隔 T = P × ⌈R ÷ P⌉，P = I + w。讀數 60 分鐘過期，沒有讀數的時間比例是 max(0, 1 − 60 ÷ T)。

- 原本 R = 60、I = 30、w ≈ 3：T = 66，比例 1 − 60 ÷ 66 = 9%。帳本實際量到 T 的中位數是 66 分鐘，ChatGPT 有 9% 的時間沒有可用讀數，兩者吻合。
- 改成 R = 30：T = 33，只要 w < 30 就沒有空檔（`test_default_refresh_leaves_no_gap_79`）。Claude 端點的讀取次數變成每小時不到 2 次，離上面的 30 次還很遠。
- 已經在 `secretary.toml` 寫了 `usage_refresh_min = 60` 的人，更新後不會自動改：把那一行改成 30，或刪掉改用預設，再重新啟動祕書。
- 副作用：「連續 3 次檢查失敗就提醒重新登入」會從約 3 小時縮短到約 1.5 小時。

參考：[OpenClaw usage tracking](https://docs.openclaw.ai/concepts/usage-tracking)、[CLI backends](https://docs.openclaw.ai/gateway/cli-backends)。
