# AI 使用紀錄

> **English summary.** What we record about AI use and where (Digital Agency guidebook §1.4.3): one record per task or PR, not per prompt; the PR is the record, with fields the PR template asks for; private details stay in the private data repo; agent command history comes from Claude Code transcripts (kept 90 days) and the platform activity log.

指南說紀錄以「工作單位（任務、PR）」為單位即可，不必每次對話都記（§1.4.3 ①）。本專案的做法：**PR 就是紀錄**，既有的 Git、PR、issue 能看到的就不重抄。

## 記什麼

| 指南的項目 | 記在哪裡 |
| --- | --- |
| 日期、使用者、工具與模型 | PR 的作者、時間；PR 範本「作者模型與工具」；審查模型 |
| 指示摘要（一兩句，看得出做了什麼；不只放雜湊值） | PR 範本「主要指示」；任務單是 issue |
| 輸入資料的最高等級 | PR 範本「輸入資料等級」：公開／一般／私密（[data-boundary](data-boundary.md)）。私密要寫採取的措施 |
| 產出概要、採用與否 | PR 本身（合併＝採用、關閉＝不採用）；審查留言 |
| 關聯的 PR／commit | 就是 PR |
| 代理執行的指令、外部呼叫、主人核准 | PR 範本「對外動作與主人核准」；指令細節在 Claude Code 對話紀錄與平台活動紀錄（下表） |

依用途決定記多細（§1.4.3 ① 的分級）：

- **一般程式修改**：模型與 PR 就夠。
- **影響設計的決定**：另寫 ADR，記下為什麼。
- **碰到私密資料**：加記資料等級與措施，細節只寫在私有 repo。
- **代理自己改檔、跑指令**：加記執行紀錄與主人核准。

## 執行紀錄從哪裡來

| 來源 | 內容 | 保存 |
| --- | --- | --- |
| Claude Code 對話紀錄（筆電本機） | 讀過的檔案、跑過的指令、權限詢問與回答 | 依 `cleanupPeriodDays` 自動刪；`.claude/settings.json`（#74）設 90 天，配合每季清點 |
| 平台活動紀錄 `ledger/platform-activity.jsonl`（私有 repo） | 平台哪段時間在用哪家模型（[attribution](attribution.md)） | 私有 repo，跟帳本一樣保存 |
| 故障紀錄 `incidents/`（私有 repo） | 自我修復做過的步驟（[self-healing](self-healing.md)） | 私有 repo |
| GitHub | PR、審查留言 | repo 存在就一直保留；CI 的 log 與 artifact 依 GitHub 的保存期限（預設 90 天）|

## 保存規則（§1.4.3 ②）

- **放哪裡**：公開的部分在 GitHub PR；含私密內容的只放私有 repo `ai-workbench-data`。不只留在筆電本機。
- **防竄改**：公開 repo 的 `main` 有分支保護（必須 PR、禁止 force push）。私有 repo `ai-workbench-data` **沒有**：GitHub 免費方案的私有 repo 不能設分支保護。那裡靠 Git 歷史與 GitHub 上的 push 紀錄事後查核，不算防竄改。
- **不多複製**：紀錄寫摘要，不貼完整提示詞或輸出；私密內容不寫進公開 PR。
- **對話紀錄**：會包含模型讀過的內容（可能有密鑰），等級視同私密，只留在筆電，不進任何 Git repo。
- **貼證據前先遮蔽**：PR 裡貼的指令輸出、截圖、log，先遮掉 token、帳號、機器網址與個資。
