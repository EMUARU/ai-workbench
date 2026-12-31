# 私密與一般對話（Private and general conversations）

一般對話只看得到一般記憶；私密對話看得到私密記憶，也看得到一般記憶；私密對話學到的東西只存進私密記憶。

General conversations see only general memory. Private conversations see private and general memory, and what they learn is written to private memory only.

**記憶是記憶，對話不是記憶**（草，2026-12-13）。記憶＝工作區裡的記憶檔（`MEMORY.md`、`USER.md`、`memory/`），只有明確要記下來的東西才寫進去。對話紀錄只是對話紀錄：私密對話本身不會變成私密記憶，也不會被記憶搜尋讀到。OpenClaw 預設就不把對話紀錄放進記憶搜尋（要同時開 `memory.search.experimental.sessionMemory` 並在 `sources` 加 `"sessions"` 才會），`audit` 的 `transcripts` 規則會擋住有人把它打開。對話紀錄存在各代理自己的對話庫，一般代理讀不到私密代理的（見下面 `sessions` 規則）。

Memory is memory; conversations are not memory. Only what is deliberately saved goes into memory files. Transcripts are never indexed into memory search (OpenClaw's default; the `transcripts` audit rule keeps it that way), and the general agent cannot read the private agent's transcripts.

## 怎麼做到（不自己寫記憶）

用 OpenClaw 內建的多代理：兩個代理各有自己的工作區和記憶索引。

| | 一般（`main`） | 私密（`private`） |
| --- | --- | --- |
| 工作區 | `openclaw-workspace` | `openclaw-private`（不能放在一般工作區裡面） |
| 記憶檔 | 自己的 `MEMORY.md`、`USER.md`、`memory/*.md` | 自己的那幾個檔 |
| 讀得到一般記憶 | 是 | 是，用 `memory.search.extraPaths` 指向一般的記憶檔（只讀，不會寫回去） |
| 讀得到私密記憶 | **否** | 是 |
| 模型 | 照常 | 照常用雲端（草 2026-12-12 選擇）；可選 `--local-model` 讓內容不出筆電 |
| 記憶搜尋 | 照常 | 關鍵字搜尋（`provider: "none"`），不需要另外的向量服務 |

設定產生與檢查：

```bash
python -m ai_workbench.scopes render D:\AI_Workbench\openclaw-workspace D:\AI_Workbench\openclaw-private
python -m ai_workbench.scopes audit --openclaw D:\AI_Workbench\runtime\node\openclaw.cmd
```

`render` 印出要併進 `openclaw.json` 的設定（含 `agents.defaults.systemAgent`：有兩個代理時 OpenClaw 要知道系統工作歸誰；一般代理也改成關鍵字搜尋，因為預設的向量搜尋要 API 金鑰、筆電上沒有時會什麼都搜不到）；`openclaw memory index` 只能在 Gateway 停止時跑；`audit` 用 `openclaw config get` 讀目前設定，列出每條可能讓一般對話看到私密內容的路徑（error 會讓結束碼變 1）。

## audit 檢查的洩漏路徑

| 規則 | 問題 | 依據 |
| --- | --- | --- |
| `workspace` | 兩個代理共用工作區，或一個在另一個裡面 | 記憶索引以工作區為單位 |
| `extraPaths` | 一般代理或**全域**的 `memory.search.extraPaths` 指到私密工作區（全域的會加到每個代理） | OpenClaw `reference/memory-config.md`：全域與代理的 extraPaths 會合併 |
| `transcripts` | 任一代理（或全域）把對話紀錄放進記憶搜尋（`experimental.sessionMemory` 加 `sources` 含 `"sessions"`）：違反「對話不是記憶」 | `reference/memory-config.md`：兩個都設才會索引對話 |
| `sessions` | 預設 `tools.sessions.visibility = "all"` 且代理互通開著：一般對話能用 `sessions_history`／`sessions_search` 讀私密對話紀錄 | `gateway/config-tools/sessions-and-subagents.md`：「Cross-agent access is on by default」 |
| `files` | 一般代理的檔案工具能開工作區外的檔案 | `tools.fs.workspaceOnly` |
| `private-writes` | 私密代理的檔案工具能寫到自己工作區外，例如把私密內容存進一般的 `MEMORY.md`，一般代理就讀得到（反方向的洩漏，2026-12-19 補上） | `tools.fs.workspaceOnly` |
| `facts` | 事實外掛（[facts.md](facts.md)）讓一般代理讀到私密的事實檔，或把私密的事實存到私密工作區外 | 外掛自己讀檔，不經過代理的檔案工具 |
| `commands`（警告） | 一般代理能跑指令，指令能讀任何檔案 | 同一個 Windows 使用者下沒有作業系統層級的隔離 |
| `model`、`embeddings`（只在 `--local-only`） | 私密代理用雲端模型，或向量用預設的 OpenAI | `concepts/memory-search.md`：未設定時向量送 OpenAI |

## 怎麼分辨一般和私密（草的問題）

1. **主人自己選入口。** OpenClaw 網頁左上的代理切換器有「一般」和「私密」兩個，名字不同、頭像不同。預設是一般。
2. **一般對話存記憶前會先問。** `config/templates/general-agent-rules.md` 加進一般代理的 `AGENTS.md`：遇到健康、感情、金錢、身分、登入、法律的內容，先問「要存成私密嗎？」，拿不準就問，不猜。
3. **事後可以搬。** `python -m ai_workbench.scopes scan <一般工作區>` 列出一般記憶裡看起來私密的句子；`scopes move <檔案> <行號…> --to <私密工作區>` 一次把那幾行搬到私密記憶（先寫私密，再整檔替換一般記憶，中斷只會重複不會遺失；看起來不私密的行要加 `--force` 才搬）。
4. 原則：寧可多問一次，也不要存錯地方。

偵測用的是中英文關鍵字清單（`scopes/sensitive.py`），只負責「該不該問」，不負責判斷；最後由主人決定。

## 私密對話留多久

ADR 0008：最後一次用過 30 天後刪掉，也可以馬上刪（#154）。OpenClaw 沒有只給一個代理的設定，`pruneAfter` 只是收起來、不是刪，所以由祕書的背景程序每天問一次 Gateway、刪掉過期的。

1. `openclaw.json` 的 `session.maintenance`，兩個都管所有代理：
   - `resetArchiveRetention = "10m"`。OpenClaw 刪對話時會留一份壓縮備份，這個設定讓它 10 分鐘後消失。一般對話刪了之後也只能在 10 分鐘內救回來。
   - `coldStorage.enabled = false`。OpenClaw 預設把 30 天沒用的對話收進壓縮檔（`agents/<代理>/sessions/cold/`），而且連對話刪了也不清那些檔案。關掉只是不再收新的，資料庫會大一點。以前收的，祕書每天會刪掉「私密、OpenClaw 的資料庫已經不用」的那些；一小時內的新檔留到下一次。
2. `secretary.toml`：`[private] private_keep_days = 30`（預設 0，不刪）。**第一次打開會把已經過期的一次刪完，不能復原**，先用 `secretary private list` 看。
3. 馬上刪：`secretary private forget <哪一段>`，或 `--all`。
4. 用安裝程式的人：設定頁的「私密對話 30 天沒用就刪掉」，預設關著，打開就是上面 1 和 2。自己寫進 `secretary.toml` 的天數不會被改掉。
5. `python -m ai_workbench.scopes audit --secretary <secretary.toml>` 會說哪一個還沒設。連續 3 天清不掉，小窗的「外面的事」會說。

這些只處理鍵和時間，不讀、不印對話內容。

刪不到的，要知道：

- 代理的主對話（`agent:private:main`）OpenClaw 不給刪，改成清空。它若天天有人用，舊的話就不會過期。小窗的私密對話會每次開新的一段，不用主對話。
- 按過 `/new` 或 `/reset` 之前的話，OpenClaw 留著而且沒有方法可以刪。私密對話不要用這兩個。
- 搜尋索引裡會留下個別的字，沒有順序、標成已刪，OpenClaw 找不到；等 SQLite 自己整理才消失。
- 清空主對話的那一瞬間剛好有新訊息進來，那一則也會不見（其他對話不會，OpenClaw 會先比對）。
- 寫進私密記憶的事、送給模型廠商的內容、整台電腦的備份，不在這裡。

## 已驗證與未驗證

| 項目 | 狀態 | 證據 |
| --- | --- | --- |
| 一般代理搜不到私密記憶；私密代理搜得到兩邊 | **已實跑（雲端＋筆電）** | 筆電 OpenClaw 2026.12.10（2026-12-13）：一般搜不到私密測試字、私密兩邊都搜得到，`audit --openclaw` 零錯誤，測試筆記已刪。雲端乾淨安裝 OpenClaw 2026.12.8，套用 `render` 產生的設定，`openclaw memory index` 後 `memory search`：一般搜私密關鍵字 → `[]`；私密搜一般關鍵字 → `../ws-general/MEMORY.md`；私密搜自己的 → `MEMORY.md` |
| `render` 的設定 OpenClaw 接受 | 已實跑 | 同上，設定通過 OpenClaw 載入檢查 |
| `audit --openclaw` 讀得到真實設定 | 已實跑 | 對同一個安裝跑，只回報 `commands` 警告 |
| 每條洩漏路徑都會被抓到（含上層資料夾、相對路徑、`agents.defaults`） | 已測 | `tests/test_scopes.py` |
| 不變量「私密不會流到一般」：一般讀不到私密（extraPaths、sessions、檔案工具）＋私密寫不到一般（`private-writes`）＋程式只有 `move` 會寫記憶且只從一般搬到私密 | 已測（性質測試） | `tests/test_scopes_invariant.py`：隨機產生 Windows／POSIX 工作區，`render` 的設定一律零錯誤；一般或全域記憶路徑指到私密（本身、子資料夾、上層、`..` 相對路徑）一律報錯 |
| 過期和馬上刪的私密對話真的不見，一般的不受影響 | 已實跑（雲端，OpenClaw 2026.12.10、假的模型） | `scripts/e2e_private_chats.py` 在每個資料表、檔案和解開的壓縮檔裡找那個字，也試了已經收進壓縮檔的對話；筆電上還沒打開 |
| 獨立審查 | 已做 | 不帶脈絡的 code-review 代理找到 10 項，全部修正並加測試（見 PR） |
| 向量搜尋（embeddings）也隔離 | 未實跑 | 雲端沒有向量服務，只驗證了關鍵字搜尋；索引是每個代理各一份，私密選擇關鍵字搜尋所以不受影響 |
| 一般對話用 `sessions_list`、`sessions_history`、`sessions_search`、`sessions_send` 讀不到私密對話 | 已實跑（雲端，OpenClaw 2026.12.10 和 2026.12.23、假的模型，2026-12-31） | `scripts/e2e_private_transcripts.py`：只證明這四個工具的 6 種用法。OpenClaw 的預設值 6 次都讀到私密的話，`render` 的設定 6 次都被拒絕或沒有結果。筆電上還沒跑 |
| 一般代理存記憶前會先問 | 未實跑 | 是給模型的規則，要在筆電上對話測幾次 |

## 剩下的風險（要知道）

- 私密對話用雲端模型，內容會送到 OpenAI 或 Anthropic（草的選擇）。
- 一般代理如果能跑指令、或叫 Claude Code／Codex 做工程，它們在作業系統上讀得到私密工作區，也讀得到私密對話的資料庫（2026-12-31 實測：一般代理用 `exec` 在 `agents/private/agent/openclaw-agent.sqlite` 找得到那句話）。真正的隔離要另一個 Windows 使用者或加密，目前不做，audit 會一直提醒。
- 私密代理能跑指令時，指令也能寫進一般工作區（和上一條對稱）；`private-writes` 只管檔案工具。
- 捷徑（symlink／junction）audit 看不到：把私密資料夾連到一般工作區裡就繞過。不要建這種捷徑。
- 私密記憶備份到私有 repo 時已加密（ADR 0031），要主人先做鑰匙才會開。
