# 換廠商

平台用哪幾家 AI，寫在祕書設定檔 `secretary.toml` 的 `[vendors.<id>]`，不必改程式。用量總表、每半小時的額度讀取與登入檢查、桌面「重新登入 AI」選單都照這張表。改完重新啟動祕書就生效；寫錯欄位會在啟動時指出來。

內建 ChatGPT、Codex、Claude、Muse（啟用）和 Gemini（關閉）。設定檔只寫要改的部分。

## 停用一家

```toml
[vendors.muse]
enabled = false
```

舊讀數留在帳本，但總表不再顯示，也不再檢查登入。

## 啟用 Gemini

1. 安裝 Google 的 [Antigravity CLI](https://antigravity.google/docs/install?tab=cli)（指令是 `agy`；2026-06-18 起取代個人帳號用的 Gemini CLI）。
2. 設定檔加上：

   ```toml
   [vendors.gemini]
   enabled = true
   ```

3. 用桌面「重新登入 AI」選 Gemini 登入。
4. 額度手動記：自己在終端機跑 `agy usage` 看，再用 `secretary usage quota gemini weekly <百分比> --reset <重置時間>`。祕書不會定時去跑，因為 Google 論壇的回覆說個人方案不支援程式輪詢（[usage.md](usage.md)）。沒記之前額度是不明，不會當成 0%。
5. 登入失效不會推播，理由同上。

Gemini 的指令取自官方文件，**還沒有在這台筆電實際跑過**（2026-12-20 沒有訂閱）。

## 加一家新的

```toml
[vendors.acme]
name = "Acme"
login = ["acme", "login"]          # 本人登入用
check = ["acme", "whoami"]         # 結束碼 0 = 已登入
signed_out = ["please sign in"]    # 出現這段字才算已登出；沒填就不會推播失效提醒
usage_cmd = ["acme", "quota", "--json"]

[vendors.acme.windows.weekly]      # 5h、daily、weekly、monthly
left = "limits.0.left"             # 已用百分比用 used，剩餘百分比用 left
reset = "limits.0.reset"           # ISO 時間，或 Unix 秒、毫秒
```

| 欄位 | 用途 |
| --- | --- |
| `plan_name` | 總表上的名稱，沒填就用 `name` |
| `quota` | `false`：沒有自己的額度（例如 Codex 和 ChatGPT 共用） |
| `watch` | `false`：登入失效不推播 |
| `openclaw` | 額度改由 OpenClaw 讀時，填它的廠商代號（例如 `openai`） |
| `usage_cmd` | 印出額度 JSON 的指令；也填了 `openclaw` 時，只在 OpenClaw 沒有讀數時才跑 |
| `line` | 指令每行印一個 JSON 時，取含有這個欄位的最後一行。自己同時改了 `usage_cmd` 和 `windows` 時，內建的 `line` 不會沿用，要用就自己寫；沒有 `line` 時，逾時不會停一天，因為看不出有沒有用掉模型回合 |
| `signed_in` | 結束碼 0 之外，輸出還要有這段字才算已登入 |
| `as_of`、`reason`、`idle_reason` | 讀數時間、沒有讀數的原因、哪個原因只代表「這個視窗還沒用過」 |

沒有指令能讀額度的廠商，用 `secretary usage quota <id> weekly <百分比> --reset <重置時間>` 手動記。

路徑用 `.` 分段；清單可以用位置（`limits.0`）或條件（`limits.kind=session`，取第一個 `kind` 是 `session` 的）。

## 不在這張表裡的

- **派工**：哪一家能接工作由 `router.toml` 的 `[accounts.<id>]` 和 `[routes]` 決定（`docs/router.md`）。新廠商沒寫進去就不會自動派工。
- **Claude 登入到期**：只有 Claude 有已知的到期日，換新與提醒是專用程式；停用 Claude 時會一起停。
- **你和平台各用多少**：只分得出 ChatGPT、Claude、Muse 的平台活動；其他家的活動記為「分不出」。
