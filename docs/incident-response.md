# AI 相關事故處理

> **English summary.** What to do when an AI tool leaks a secret, takes an action nobody approved, spends money, or moves private data where it should not be (Digital Agency guidebook §1.4.4, §1.4.5, §2.4 C), adapted to a one-owner project: stop, preserve, report to the owner, rate, record in the private repo, notify vendors where needed, fix with a test, resume only after checks.

指南的流程是給政府機關的（通報資安負責人、CAIO、個人情報保護委員會）。本專案只有一位主人，所以每一步改寫成「誰做、做什麼」。

## 什麼算事故

發生了，或**懷疑**發生了，就照這份處理（§1.4.5 ①，改寫成本專案的例子）：

- 用了沒核准的工具、模型或 MCP；或者私密資料送到了不該去的模型（例如私密對話被分派到一般用途的模型）。
- 密鑰、token、登入資料出現在公開 repo、log、PR、對話或推播裡。
- 代理做了沒核准的事：push 到 main、刪檔、對外送出訊息、改設定、打開付費通道。
- 花費或額度異常：短時間大量呼叫、超過月上限、沒見過的送出目的地。
- 私密記憶出現在一般對話（隔離失效）。
- AI 寫的程式在主人實際使用的平台上造成損害。（審查或測試階段就抓到的，是一般品質問題，不算事故。）
- 產出可能侵犯他人權利（照抄來源不明的程式或內容）。

## 嚴重度

| 等級 | 例子 | 多快處理 |
| --- | --- | --- |
| S1 | 密鑰外洩、錢被花掉、對外送出了不該送的東西 | 立刻 |
| S2 | 私密資料跑錯地方、代理做了沒核准但可還原的事 | 當天 |
| S3 | 差點發生，被權限規則、hook 或審查擋下 | 下次排工作時 |

## 步驟

| # | 指南 §1.4.5 | 本專案怎麼做 | 誰 |
| --- | --- | --- | --- |
| 1 | 立即處置 | 停掉那個代理或工作階段。要停 Gateway 時，**先停自我修復**（`scripts\windows\uninstall-doctor.ps1`，不刪設定與紀錄），否則它 5 分鐘內會把 Gateway 重新啟動；必要時再停祕書背景程式。外洩的登入資料**先撤銷再說**：該家的設定頁登出或撤銷 token（OpenAI、Anthropic、Meta、GitHub `Settings → Developer settings`），換掉 ntfy 頻道名稱 | 發現的代理先停自己並通知；撤銷由主人做 |
| 2 | 保全證據 | 不刪、不改對話紀錄、log、PR、推播紀錄。Claude Code 的紀錄會在 `cleanupPeriodDays`（本 repo 設 90 天）後自動刪，S1／S2 要先把原檔**複製到筆電上 Git 以外的資料夾**保存（例如加密的本機備份）。原始紀錄可能含外洩的 token，**不進任何 Git repo**，私有 repo 也不行；進 repo 的只有步驟 5 的摘要 | 主控代理 |
| 3 | 第一次報告 | 用祕書推播通知主人，**只寫一句不含細節的提醒**（例如「有一件 S1 事故，請到筆電看」），不寫密鑰、檔名或內容；細節只在筆電上看。推播頻道本身外洩時，先換掉頻道名稱，改用筆電的 Windows 通知（自我修復已在用）或主人自己的手機訊息提醒；不用外洩的頻道 | 主控代理 |
| 4 | 判斷等級 | 依上表；不確定就往高的算 | 主人 |
| 5 | 記錄 | 在私有 repo 寫 `incidents/security/YYYY-MM-DD-<簡述>.md`：時間、哪個工具與模型、送出了什麼（摘要；密鑰只寫是哪一把、末四碼以外遮蔽）、影響範圍、已做的處置 | 主控代理起草、主人確認 |
| 6 | 通知第三方 | 密鑰外洩到 GitHub：撤銷後確認 GitHub secret scanning 的警告已處理。涉及**別人**的個資時，查適用的個資法規再決定（指南引用的是日本法，不直接適用） | 主人 |
| 7 | 找原因、防再發 | 寫一個能重現的測試；規則要改就寫進 `AGENTS.md`、權限設定或 hook，**寫成具體禁止事項，不寫「要小心」**（§2.1.2 ③）；改變方針就寫 ADR。公開 issue 只寫去識別化的摘要 | 模型團隊，另一家審查 |
| 8 | 恢復使用 | 下面的檢查全部打勾，主人說可以才恢復 | 主人 |

## 恢復前檢查

- [ ] 外洩的登入資料都已撤銷並換新
- [ ] 防再發的測試或規則已合併
- [ ] `python -m ai_workbench.scopes audit` 沒有發現（私密隔離相關時）
- [ ] 帳本裡的花費與各家帳單對得上（花費相關時）
- [ ] 紀錄檔已寫完並推到私有 repo
- [ ] 停過的東西都裝回來了：自我修復重新安裝（`scripts\windows\install-doctor.ps1`，見 [self-healing](self-healing.md)）、祕書背景程式、Gateway；`python -m ai_workbench.doctor check` 全部正常

## 演練

[ADR 0013](adr/0013-reliability-first-and-delivery-metric.md) 的失敗演練加一項：假裝一把 token 外洩，照步驟 1–3 跑一次，量從發現到撤銷花多久。
