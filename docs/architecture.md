# 架構概要

最後更新：2026-12-26。依據 [ADR 0017](adr/0017-zero-based-2027-strategy.md)（產品與路線）、[ADR 0018](adr/0018-boss-layer-above-orca.md)（在 Orca 之上當老闆層）。舊版架構與逐週計畫在 [封存](archive/2026-12-architecture-and-build-plan.md)。

## 三層

```
 入口       手機 ─┐ Tailscale（不開公開端點）
            筆電 ─┴─► 自製手機小窗（聊天、任務清單、額度；docs/panel.md）
                      OpenClaw 網頁介面（同一段對話，電腦上用）
                               │
 老闆層     本 repo：分派規則 · 額度帳本 · 交付證據 · 私密／一般分開 · 祕書 · 自我修復
 （自建）              │                    │
                       ▼                    ▼
 執行層     OpenClaw（runtime、記憶、子代理）    Claude Code、Codex（寫程式）；Orca 還沒裝
                       │                    │
 模型       訂閱：ChatGPT Plus（含 Codex）· Claude Pro · Muse（手動）· 付費通道（預設關、月上限）
```

- **入口**：手機用自製小窗，電腦用 OpenClaw 網頁介面，兩邊是同一段對話（[ADR 0025](adr/0025-chat-inside-the-phone-panel.md)）。對主人來說只有一個總管，哪一家在回答不重要：一家用完就換另一家接（[ADR 0032](adr/0032-one-agent-whoever-answers.md)）。
- **老闆層**是我們唯一自建的部分：決定工作交給誰、守住額度、要求證據、隔開私密內容、主動提醒。
- **執行層**用現成的：OpenClaw 當 runtime，寫程式目前直接用 Claude Code 和 Codex；Orca 的筆電試用延到 2 月。我們不重寫 worktree、代理面板或 diff 審查（[ADR 0018](adr/0018-boss-layer-above-orca.md)）。
- **主機**：現在跑在筆電。2027-01 試一個月雲端主機，只放非私密資料。

## 自建元件

| 元件 | 路徑 | 做什麼 | 狀態 |
| --- | --- | --- | --- |
| 分派規則 | `src/ai_workbench/router/` | 依新鮮的額度讀數決定交給哪一家；讀數不明就不自動派；強模型配速並保留給主人 | 筆電上每輪自動選模型（12-24 起；自己選過模型的對話照選的）；重試、子代理、排程還沒經過它 |
| 額度與花費帳本 | `router/usage.py`、`router/attribution.py` | 整體用量；分開主人自己用的和平台用的；讀不到的直接說讀不到 | 可用，每 30 分鐘自動讀；Muse 幾乎讀不到 |
| 交付證據 | `router/outcomes.py`、`evals/` | 記錄每件派出的工作結果（通過／重做／升級），重做率高的類型直接交給強模型；評測題格式 | 以測試判定交付已可用，真實工作交付過一次（12-22）；準時率還沒有程式在算 |
| 私密／一般分開 | `src/ai_workbench/scopes/` | 兩個 OpenClaw 代理、各自記憶；稽核八條外洩路徑 | 筆電上線、稽核 0 錯誤；記憶搜尋的隔離實測過，讀對話紀錄那條（#48）還沒測 |
| 記憶：一件事一行 | `plugins/facts/` | 主人說過的事一條一行，每則訊息只帶相關的幾條（[facts.md](facts.md)、ADR 0028） | 雲端用真的 OpenClaw 和假模型驗過；12-26 筆電安裝中。記憶還沒有筆電以外的備份 |
| 祕書 | `src/ai_workbench/secretary/` | 早報、沒新事不花額度、追蹤承諾、預先準備、ntfy 推播、每日備份 | 筆電運行中；三份報告會改成任務清單（ADR 0026） |
| 手機小窗 | `src/ai_workbench/panel/` | 聊天、用說的、傳照片和檔案、任務清單、額度；每件事一張卡片（[0025](adr/0025-chat-inside-the-phone-panel.md)、[0026](adr/0026-the-list-is-changed-from-the-phone.md)、[0027](adr/0027-one-stream-per-space-short-sessions-behind.md)） | 筆電運行中；卡片 12-26 安裝中；真的手機上試得還少 |
| 自我修復 | `src/ai_workbench/doctor/` | 每 5 分鐘健康檢查、分級修復、只把做不到的那一步交給主人 | 筆電運行中 |
| 拒答改派 | `evals/refusal.py`、`router/legality.py` | 量出哪個訂閱模型過度拒答，合法要求改派；合法性是硬底線 | 可用；付費通道預設關 |
| 團隊模式 | `skills/team-mode/` | 主導、在 worktree 實作、另一家審查、以測試為準 | 沒有在用；和 Orca 試用一起延到 2 月（ADR 0018） |

## 設計原則

1. 現成的做得好就直接用；內建功能先實測才依賴，測不過就換（ntfy、doctor 都是這樣換來的）。
2. 只用各家官方允許的登入方式與用途；自動派工前每家先查條款。
3. 讀過外部內容的任務只產出草稿；對外動作（寄送、合併、push）由程式擋住，等主人同意。
4. 不修改 OpenClaw、Orca 本體；擴充放 `plugins/`、`skills/`。
5. 公開 repo 只放程式與範本；記憶、帳本、真實設定、評測題目在私有 repo（[data-boundary](data-boundary.md)）。
6. 客製化優先：每條規則都可設定，並有合理預設。
