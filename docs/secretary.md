# 主動祕書

> 祕書是[服侍團隊](service-team.md)裡**總管的眼睛和行事曆**（[ADR 0020](adr/0020-service-team-not-a-secretary.md)）。程式與指令仍叫 `secretary`，老闆看到的名字之後改由設定決定。

讓平台像祕書一樣主動找你：早上給晨報、白天有新事才提醒、追你答應過的事、晚上收尾、週日回顧。
目標是做得比 Claude Duet 更好用：

| | Claude Duet | 本平台祕書 |
| --- | --- | --- |
| 額度 | 和 Claude 共用，背景檢查也吃週額度 | 檢查本身不呼叫模型；有新事才用主力模型寫一則短訊 |
| 打擾 | 每幾小時固定檢查 | 同一件事只說一次，變嚴重才再說；23:00–08:00 只推最緊急的 |
| 不漏 | 沒有送達確認 | 先存結果、再推播、ntfy 接受了才算已告知；中途當掉會補送（[保證到哪裡](proofs/outbox.md)） |
| 看得到 | 信箱、行事曆 | 另外有 GitHub、CI、額度帳本、平台故障、承諾清單 |
| 隱私 | 雲端 | 都在自己筆電；信件與邀請視為不可信，只摘要不照做 |
| 規則 | 在 App 裡設定 | `secretary.toml` 有版本紀錄，自動同步進 `AGENTS.md` |

筆電關機時祕書不會動，這是 Duet（雲端）唯一明顯贏的地方。

## 打擾的上限（2026-12-19 驗證，`tests/test_secretary_bounds.py`）

記號：檢查間隔 I = 30 分、送達確認逾時 A = 90 分、每次最多 N = 5 件、安靜時段 Q = 9 小時（23:00–08:00）。

- 一天最多推 24h ÷ I = **48 次**（每次檢查最多一則），每則最多 N 件；同一件事重複出現只佔一格（2026-12-19 修：重複的項目以前會推兩行、擠掉別的事）。
- 安靜時段推出去的每一件都是「非常緊急」。
- 已確認送達的事（同來源、同一件、同急迫程度）14 天內不再推；變更急才再推。
- 沒開手機推播、代理又一直沒確認時，同一件事每 ⌈A ÷ I⌉ × I = **120 分鐘**才再推一次：一晚最多 **5 次**（23:00、01:00、03:00、05:00、07:00），一天最多 ⌈24h ÷ A⌉ = 16 次。
- 上面用 Hypothesis 隨機產生一天 48 次檢查的項目與確認成敗驗證；安靜時段判斷對一天每一分鐘比對。
- **未保證：** 每晚非常緊急的事有幾件沒有上限（來源一直產生新的非常緊急事件時每 30 分鐘都會推）。目前程式裡沒有任何來源會標非常緊急（2026-12-19 查過），所以實際上安靜時段一則都不會推；哪天加了，要不要「每晚最多 k 次」由主人決定 k。

## 怎麼運作

```text
每 30 分鐘  背景程序 secretary watch → checkin（Python，收集＋比對，約 4 秒）
              ├─ 沒有新事 → 結束（不碰 OpenClaw、不跑模型）
              └─ 有新事   → openclaw system event → 主對話跑一輪：寫短訊 → secretary reply（存好 → 推播 → 被接受才記為已告知）→ 貼到對話
08:30 / 21:00 / 週日 20:00（OpenClaw 排程）→ secretary brief → 寫晨報／收尾／週回顧 → secretary reply → 貼到對話
```

代理 10 分鐘（`reply_wait_min`）還沒寫好，推播照樣送出並註明還在整理；之後補上的回覆不會再推第二次。背景每 2 分鐘看一次有沒有欠著的推播。

白天檢查不用 OpenClaw 的觸發腳本：在 2026.12.8 上每次評估都讓 Gateway 卡住約 3 分鐘（2026-12-11 實測）。

急迫程度：`0` 只進晨報、`1` 普通（有上限時不單獨推，跟著急件或等回報）、`2` 急件、`3` 非常緊急（安靜時段也推）。`[checkin]` 兩個上限都設 0 時恢復舊行為：`1` 白天就推。

**每天打擾上限**（ADR 0020，`[checkin]`）：`1` 普通事項不再單獨推，跟著急件一起說，或等晨報、晚間收尾。`2` 急件每天最多 `max_interrupts_per_day` 次（預設 3）。`3` 非常緊急，或等不到下一則回報的事（例如 1 小時後的面試），每天最多 `max_critical_per_day` 次（預設 2），用完了可以借急件的額度。所以一天最多 2 則回報＋5 次打擾；安靜時段最多 2 次。次數在送出時就扣，沒確認送達也不會退回（OpenClaw 根本沒收到才退）。被擋下的事不會消失：來源會一直回報到事情解決，回報只把真的列出來的算成「已告知」，一個來源超過 15 件的，下次再列。兩個都設 `0` 就恢復舊行為。

**不要報告，只要清單**（#157，`[checkin] reports = false`，預設 `true`）：晨報、晚間收尾、週回顧三個排程拿掉（改完執行 `secretary jobs`、重新啟動 `secretary watch`、執行 `secretary orders --write`；改回 `true` 再做一次就建回來）。每次檢查把 GitHub、信件、行事曆、額度提醒、準備失敗、讀不到的來源寫進 `<state_dir>/outside.json`，手機小窗的「外面的事」直接列出來，不經過模型。`brief_times` 每個時間之後的第一次檢查，如果有沒說過的事（普通以上，或等你決定、做好等你確認的），手機響一次「清單上有 N 件新的等你看」；沒有就不響，也不補昨天的。推播沒開時不響，事情照樣在清單上。上限和有報告時一樣：一天最多 2 則這種提醒＋5 次打擾。會在下一次提醒前就到期的事，不等提醒，照急件的額度先說。建議把 `ntfy_click` 設成小窗的網址，點通知就直接看到清單。#152 的每月檢查沒有放在週回顧裡，關掉報告不影響它。

| 來源 | 什麼會推 |
| --- | --- |
| GitHub | 等你審查的 PR（1）、標 `urgent` 的指派（2）、main 分支 CI 失敗（2） |
| 承諾 | 2 小時內到期（1）、已逾期（2） |
| 額度 | 超過 80%（1）、到停派門檻（2，例如 Claude 70%） |
| 信箱 | 關鍵字（1）、VIP 寄件者（2） |
| 行事曆 | 1 小時內開始（1）、撞期（1） |
| 平台故障 | 只進晨報（doctor 自己會通知） |

某個來源讀不到時，晨報會寫「無法檢查 X」，不會假裝沒事。

## 承諾清單

代理在對話中聽到有時間的承諾就會自動記，你也可以直接說「記一下：週五前回覆報價」。

```text
secretary commit add "回覆報價" --due "明天 18:00"
secretary commit list
secretary commit done C1211-1
secretary commit snooze C1211-1 --due +2d
```

## 主動準備（預設關）

不只提醒，期限前先把事情準備好（ADR 0020 第一步）。`secretary.toml` 的 `[prep]` 打開後：

- **有期限的承諾**：找出期限前最後一則晨報或晚間收尾，在它之前「準備時間（預設 4 小時）＋一次檢查間隔（30 分鐘）」開始準備，所以結果一定趕得上那一則，不用另外打擾你。時間用實際的時區換算，日光節約也算對。來不及（太晚才記下的事）就立刻開始。
- **不會重複開工**：背景程序、手動指令、代理回報同時跑也一樣，每件準備只開始一次，記錄有鎖保護；決定紀錄有一行壞掉時只略過那一行，晨報會說。
- 功能關著時，「等你決定」和「準備中」都不會出現，常設規則也不加這一段。
- **固定的準備工作**（`[[prep.prep_routines]]`）：例如每週一、四 10:00 用 `tw-job-scout` 找新職缺、寫履歷草稿。
- 準備只做**草稿**，不寄出、不投遞、不合併、不付款。做完留下一個**決定**（問題、至少兩個選項、一個推薦），放進下一則晨報或晚間收尾的「等你決定」。不需要你決定就記成完成。
- 準備超過時間沒有回報，晨報會寫「沒有回報」，不會默默消失。

```text
secretary prep tick                 背景程序會自動跑；開始該準備的事
secretary prep done <KEY>           準備完成、不需要老闆決定（主代理用；受限代理由程式記）
secretary decide add "<問題>" --option "<選項1>" --option "<選項2>" --recommend 1 [--prep <KEY>]
secretary decide list | answer <ID> <選項> | drop <ID>
```

### 受限的準備代理

上面的「只做草稿」原本是寫給主代理的規則，而主代理有 shell、檔案和訊息工具，讀到惡意網頁時可能被說服去做別的事。設 `prep_agent = "prep"` 後，改由另一個 OpenClaw 代理準備，靠**工具清單**限制，不靠它聽話：

- 它只有 `web_search`、`web_fetch`。沒有 shell、檔案、訊息、子代理，也不能執行 `secretary`。
- 每次開始前，祕書先讀 `openclaw.json`：工具清單多了任何東西、有技能、沒有自己的 workspace，或讀不到，就不開始，晨報會說原因。`openclaw.json.last-good`（Gateway 最後套用的設定）也要通過，因為改了檔案不等於 Gateway 已經在用。
- 做完後再核對 OpenClaw 回報「這一輪給了哪些工具」；多了或沒有回報，就不採用。這份回報不含模型執行環境自己帶的工具（例如 ChatGPT 的 `apply_patch`），那些要靠下面的實測。
- 草稿檔（`<state_dir>/prep-drafts/`）和決定都由祕書程式寫，不是代理寫。問題和選項限制字數、不准有連結，在晨報標成 `[外部內容]`。
- 背景程序一次做一件，每件約 30 分鐘為限（手動 `prep tick` 可能和它同時做不同件）。開始前先問 OpenClaw 在不在，不在就等下次檢查；交出去之後失敗或逾時不重做（可能還在跑），晨報說沒有完成。

`openclaw.json` 的 `agents.entries` 加：

```json
"prep": {
  "workspace": "D:\\AI_Workbench\\openclaw-prep",
  "skills": [],
  "tools": { "allow": ["web_search", "web_fetch"], "fs": { "workspaceOnly": true } },
  "memory": { "search": { "provider": "none" } }
}
```

筆電實測（2026-12-22，OpenClaw 2026.12.10，ChatGPT 執行環境）：把代理自己的規則拿掉、直接要它寫檔，系統回「No execution environment is selected for this turn」，檔案沒有產生；讀 `127.0.0.1` 和 `file://` 都被擋；工具裡沒有 shell、訊息、子代理。Claude 執行環境還沒測。

要能搜尋，`openclaw.json` 要另外設 `tools.web.search.provider`（例如 `"codex"`，用同一個 ChatGPT 帳號）；沒設時受限代理只能讀網址。這是整台共用的設定，其他代理的搜尋也會改走它。

限制：

- 它還是能上網，所以給它的文字有可能出現在搜尋字或網址裡。祕書只給它那件事的標題、期限和做法；私密的事不要寫進有期限的承諾或 `prep_routines`。
- 它讀不到履歷、技能或 repo，需要那些資料的準備（例如客製履歷）還不能交給它。
- 草稿是外部內容，用會自動載入圖片的程式打開可能連到外部網站。主代理之後讀草稿、照你的選擇做下一步時，仍受原本的「先問老闆」規則管，那一段還是規則，不是隔離。

## 驗收把關

交辦出去的工作，只有**程式自己跑過驗收條件而且全部通過**才算完成（ADR 0020 第二步、#59）。做事的模型說「好了」不算。

```text
new → running → executed → verified → delivered → accepted
                   ↑           │
                   └── 沒過退回 ┘
```

- 驗收條件在動工前寫好（可以跑的指令，最多 10 個，不經過 shell，不能含 `; & | < > ` $`）。反斜線照寫，`C:\Tools\check.exe` 不會被吃掉（所以 `a\ b` 是兩個參數，含空格請用引號）；含特殊字元時建議寫成 JSON 陣列 `["C:\\a b\\c.exe","x"]`。
- 驗收條件是**老闆的指令**，用老闆的權限執行，等於你自己跑它；不要把密碼或 token 寫在參數裡。
- 這段規則一律寫進 `AGENTS.md`（`secretary orders --write`），和 `[prep]` 有沒有打開無關。
- `work start` 把目標、條件、產出位置凍結並記下雜湊。之後紀錄檔若出現改條件、改原本的建立紀錄、跳狀態、對不上或自相矛盾的驗收結果，這件工作就標成「紀錄有問題」停下，晨報會點名，等你看過。紀錄存在 SQLite（`work_file`，放本機磁碟），每次寫入是「檢查＋寫入」一個交易，當機不會留下半筆；資料庫裡有讀不懂或對不到工作的資料時，所有寫入都停下，要先修好。`work_file` 指到不是工作紀錄的檔案（例如舊的 `work.jsonl` 或別的資料庫）會直接報錯，不會去改它；只讀時不會建立檔案。
- 每次狀態變化都由同一套規則檢查，寫入和重讀紀錄時都一樣；沒有任何一筆紀錄能直接把狀態設成通過。
- `work verify` 先登記「我在驗收第 N 次回報」，再自己跑每個條件（全部共 30 分鐘上限，單一條件 10 分鐘），記下跑了什麼、結束碼、狀態（ok／failed／timeout／error／skipped）、stdout 與 stderr 各自的 SHA-256、開始與結束時間，最後**一筆**寫入。只有 `work verify` 能登記與記錄結果，沒有其他指令；整個驗收期間握著這件工作專屬的檔案鎖，同一件工作同時只會有一個驗收在跑（行程結束時系統自動放開）；每跑一個條件前也會續約登記。超過總時限才結束的條件算不過；最後算產出雜湊的時間不算在總時限內。驗收中途又有人回報新版本，舊的結果不會被記到新版本上；登記被接手的驗收在下一個條件前就停下、不記任何東西；程式出錯時會釋放登記。時間要帶時區。
- `work add --output <檔案>`：路徑在建立時就轉成絕對路徑，只接受一般檔案。驗收條件在建立工作時的資料夾執行（`work add` 記下當下資料夾）；帶資料夾的相對程式路徑（`tools/check.exe`、`.\check.exe`）也以那個資料夾為準。驗收前後各算一次 SHA-256，前後不同就不過（換掉又換回原內容的情況偵測不到）；交付時位置必須是同一個檔、內容沒被改過。改過就 `work reopen <ID>` 回到進行中、重新回報與驗收（舊證據保留）。
- 做好、送到的工作會出現在晨報「交辦的工作：做好了，等你確認」（只寫幾項驗收全過，不顯示指令參數）；退回 3 次還沒過也會點名。
- 交付時手機會收到一則「W1222-1 做好了，等你確認」（只有編號，內容不經過 ntfy；位置、每項結束碼、產出雜湊在 `secretary outbox` 和對話裡）。它算進每日 `max_interrupts_per_day`。次數用完或安靜時段先等著；等待中若晨報或晚間收尾已經列出它，或你已經接受，就不另外推。`deliver` 記下後當掉也會補推。
- 「接受」是老闆的話。現在由代理照老闆的回覆執行 `work accept <ID> --ref "<老闆在哪裡說的>"`（`--ref` 必填），紀錄會標成「代理轉述」；還沒有只限老闆本人的通道（手機面板之後補）。
- 限制：上面的檢查擋得住錯誤、競爭和粗糙的竄改，擋不住能直接寫資料庫或呼叫內部程式的人偽造一整套前後一致的紀錄。受限的準備代理不能執行 `secretary`，但主代理和它的子代理可以，所以對它們來說這些規則是**防失誤，不是防惡意**；要防惡意需要行程或檔案權限的隔離（證明的假設 A1）。Windows 上 `.bat`／`.cmd` 會經過 cmd.exe，參數規則和一般程式不同，驗收條件盡量直接呼叫程式。輸出雜湊是對解碼後的文字算的。驗收輸出的最後 300 字會留在紀錄檔裡。

```text
secretary work add "<目標>" --check "<指令>" [--check ...] [--output <檔案>]
secretary work start <ID> --executor <誰> | executed <ID> [--note ...] | verify <ID>
secretary work reopen <ID> [--why ...] | deliver <ID> [--where <位置>] | accept <ID> --ref <出處>
secretary work list | show <ID>
```

## 每日備份（預設關）

設了 `[paths] backup_dir`，背景程序每天做一次；`secretary backup` 立刻做。

1. 用 SQLite 自己的備份功能複製 `work_file`，檢查後留 `backup_keep_days` 天（預設 14）。最新一份不會刪。紀錄若少了任何一份舊備份已有的內容（例如誤刪後重新開始），就停下並報失敗，不會蓋掉舊備份。
2. 匯出成 `work-export.jsonl`（放在 `work_file` 旁邊），並當場還原一次比對。還原：`secretary backup --restore <匯出檔> <新檔名>`，不會覆蓋既有檔案。
3. `backup_push = true` 才會上傳：把 `data_repo` 的 `config/`、`ledger/`、`incidents/`、`secretary/` 送到同一個私有 repo 的 `laptop` 分支。不碰 main、不強制推送，也不動正在用的資料夾。確認不了 repo 是私有的、裡面有連結或不是文字的檔案，內容像登入資料（只認得常見格式），或工作紀錄少了那個分支已有的內容，就不上傳。

失敗會在下一輪再試；到了晨報還沒恢復，晨報會寫出來，自己恢復的就不提。沒打開上傳時，備份只留在這台電腦：擋得住誤刪和檔案壞掉，擋不住硬碟壞掉。OpenClaw 的狀態和登入不在範圍內（見 `docs/data-boundary.md`）。

### 記憶（ADR 0031，預設關）

設了 `[backup] memory_files` 和 `[paths] memory_key`，每日備份會把記憶加密，每個範圍（一般、私密）一個檔，放在 `work_file` 旁邊的 `memory/`，跟著上面第 3 步上傳。沒有鑰匙的人，包括看得到 repo 的程式，都打不開。

1. **做鑰匙**：`secretary memory-key new`。只做一次，不會覆蓋。
2. **存第二把**：主人在筆電前時跑 `secretary memory-key show`，記事本打開後把那一行存進密碼管理器。**沒存的話，筆電壞了備份就打不開。** 鑰匙不會印在畫面上，也不要貼進對話。
3. **確認存對**：`secretary memory-key check`，從密碼管理器貼回來比對。

還沒確認過第二把時，每次備份的紀錄都會提醒。

內容沒變就不重傳；寫完當場打開比對。記憶檔不見、變空，或少了備份裡已有的紀錄（弄丟後從頭記起）時，停下那一份並報失敗，不蓋掉舊的；其他備份照做，一小時後再試。私有 repo 裡那份也一樣：這台電腦沒有、鑰匙不同，或比較不完整，就不會被蓋掉。真的要用現在這份，才跑 `secretary backup --replace-memory`。直接在檔案裡刪掉幾行，分不出是不是故意的，會照常備份；舊版本都留在 git 紀錄裡，「忘掉」的事也還在舊的加密備份裡。

**筆電不見時**，在新電腦：

1. 裝好 OpenClaw（帶有 Node）、ai-workbench 和設定檔，先不要啟動祕書背景程序。
2. 取回備份：`git clone -b laptop <私有 repo 網址> restored`。
3. 用記事本開新檔，貼上密碼管理器裡的鑰匙，存成 `memory_key` 指的檔案。
4. 每個範圍跑一次：`secretary backup --restore-memory restored\secretary\memory\general.sealed <memory_files 裡 general 那個檔的資料夾>`，私密的換成 `private`。
5. 說「不覆蓋」時，表示 OpenClaw 已經在那裡開始記了：先把那裡的 `facts.md` 和 `facts-log.jsonl` 移到別的資料夾，再跑一次。
6. 工作紀錄也要還原：`secretary backup --restore restored\secretary\work-export.jsonl <work_file>`（`work_file` 不在 `secretary/` 的話，換成它的資料夾）。說「已經存在」時，把新的 `work_file`、旁邊的 `work-export.jsonl` 和 `backup_dir` 裡新的 `work-*.sqlite3` 移到別的資料夾，再跑一次。
7. 跑 `secretary backup`，成功了再啟動祕書。說「少了」或「比這裡完整」時，是上面還有一步沒做；**不要**用 `--replace-memory`。

最多少掉最後一次備份之後的事，平常不超過一天。

## 安裝（筆電）

1. 複製範本到私有 repo 並修改：`config/templates/secretary.example.toml` → `ai-workbench-data/config/secretary.toml`
2. 執行：

   ```powershell
   powershell -ExecutionPolicy Bypass -File scripts\windows\install-secretary.ps1 `
     -RepoDir   D:\AI_Workbench\ai-workbench `
     -Config    D:\AI_Workbench\ai-workbench-data\config\secretary.toml `
     -Workspace D:\AI_Workbench\openclaw-workspace
   ```

3. 手機推播（一次性）：手機瀏覽器開 OpenClaw 網頁 → 加到主畫面 → 從主畫面打開 → Settings → Notifications → Enable。

## 接 Gmail／行事曆（選用）

用 OpenClaw 內建的 `gog` skill。需要你自己在 Google Cloud 建一個 OAuth 用戶端（一次性），授權時只勾唯讀範圍。
設定好後把 `secretary.toml` 的 `mail_enabled`、`calendar_enabled` 改成 `true`。
登入資料只存在筆電的 gog 裡，不進任何 repo，也不給代理看。

## 指令

```text
secretary observe [--json]      現在看到的所有事項
secretary checkin [--notify]    有新事才 fire；--notify 交給 OpenClaw 代理
secretary watch                 背景常駐，每 30 分鐘 checkin --notify
secretary private list|forget <哪一段>|forget --all  私密對話：列出、馬上刪（docs/private-general.md）
secretary private reset-pin     忘了小窗私密對話的 PIN：清掉重設
secretary brief --kind morning  晨報素材（evening / weekly）
secretary reply <批次> --file <檔案>  存好代理的回覆、推播、記為已告知（可重複執行）
secretary ack <批次>            同上但不附回覆（舊的提示文字還在用）
secretary outbox [--last N]     最近的通知走到哪一步、內容是什麼
secretary push "<標題>"         推一則短標題到手機（ntfy），也可用來測試
secretary jobs [--recreate]     建立三個 OpenClaw 排程，在旁邊跑、只貼結果（重複的會刪掉）
secretary orders --write AGENTS.md
```

## 手機推播（ntfy）

OpenClaw 2026.12.8 的事件推播只送給「已配對」裝置，但用 Tailscale 登入的手機網頁會跳過配對，所以只收得到測試推播。祕書因此自己推：

1. 手機裝 ntfy App（免費），訂閱一個長的隨機頻道名稱。
2. 私有設定 `secretary.toml` 的 `[push]`：`ntfy_enabled = true`、`ntfy_topic = "<頻道>"`、`ntfy_click = "<OpenClaw 網址>"`。
3. `secretary push "測試"`，手機應該會響。

推播只含標題（例如「祕書：3 件新事，1 件急」），細節留在 OpenClaw。頻道名稱等於密碼，別放進公開 repo。

## 名字與主題（`[persona]`）

祕書是服侍團隊的總管（[ADR 0020](adr/0020-service-team-not-a-secretary.md)）。想換叫法就在 `secretary.toml` 加 `[persona]`：

| `theme` | 總管 | 資源 | 專員 | 驗收 | 權限 | 維運 |
| --- | --- | --- | --- | --- | --- | --- |
| `default` | 總管 | 資源 | 專員 | 驗收 | 權限 | 維運 |
| `manor` | 執事 | 管家 | 女僕 | 侍從長 | 門房 | 工匠 |
| `office` | 幕僚長 | 財務 | 專員 | 品管 | 權限 | 資訊 |

- `owner_title` 是團隊怎麼稱呼你，從「老闆、主人、老大、大人」選一個；只寫它也會套用 `default` 主題（總管）。
- `[persona.names]` 目前只能替總管另外取名（`chief_of_staff = "阿福"`；其他職責的名字老闆目前看不到，寫了會整段不套用）：1–12 個文字或數字，中間可有單一空格或「·」。自己取的名字**只出現在推播與晨報標題**；代理的常設規則裡一律用主題的職稱，這樣自由文字不會變成代理的指令。
- 會變的只有：推播標題（「執事：3 件新事」）、晨報等標題、`secretary orders` 產生的身分那一段。權限、預算、分派、驗收、記憶範圍、排程名稱都不讀它。
- 不寫 `[persona]` 就跟以前一樣叫「祕書」。寫錯（不認得的主題或職責、型別不對、含符號或看起來空白的名字）整段不套用，`secretary orders` 會在錯誤輸出說原因；`[persona]` 本身不是表格也一樣退回預設。
- 改完重跑 `secretary orders --write <AGENTS.md>`；`secretary orders --check <AGENTS.md>` 會在檔案和設定不一致、或規則區塊標記重複／不完整時回傳 1（`--write` 遇到標記壞掉也不會寫入）。
