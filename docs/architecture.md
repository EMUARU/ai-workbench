# 架構概要

最後更新：2026-12-19。依據 [ADR 0017](adr/0017-zero-based-2027-strategy.md)（產品與路線）、[ADR 0018](adr/0018-boss-layer-above-orca.md)（在 Orca 之上當老闆層）。舊版架構與逐週計畫在 [封存](archive/2026-12-architecture-and-build-plan.md)。

## 三層

```
 入口       手機 ─┐ Tailscale（不開公開端點）
            筆電 ─┴─► OpenClaw 網頁介面（換主題，日常聊天）
                      自製手機小窗（只看：等你決定、額度、任務；docs/panel.md）
                               │
 老闆層     本 repo：分派規則 · 額度帳本 · 交付證據 · 私密／一般分開 · 祕書 · 自我修復
 （自建）              │                    │
                       ▼                    ▼
 執行層     OpenClaw（runtime、記憶、子代理）    Orca（寫程式的代理：Claude Code、Codex…）
                       │                    │
 模型       訂閱：ChatGPT Plus（含 Codex）· Claude Pro · Muse（手動）· 付費通道（預設關、月上限）
```

- **入口**：每天用的是換了主題的 OpenClaw 網頁介面。手機小窗可以接同一段對話（[ADR 0025](adr/0025-chat-inside-the-phone-panel.md)）。
- **老闆層**是我們唯一自建的部分：決定工作交給誰、守住額度、要求證據、隔開私密內容、主動提醒。
- **執行層**用現成的：OpenClaw 當 runtime，Orca 管寫程式的代理。我們不重寫 worktree、代理面板或 diff 審查（[ADR 0018](adr/0018-boss-layer-above-orca.md)）。
- **主機**：現在跑在筆電。2027-01 試一個月雲端主機，只放非私密資料。

## 自建元件

| 元件 | 路徑 | 做什麼 | 狀態 |
| --- | --- | --- | --- |
| 分派規則 | `src/ai_workbench/router/` | 依新鮮的額度讀數決定交給哪一家；讀數不明就不自動派；強模型配速並保留給主人 | 指令列可用；每輪對話的 OpenClaw hook 排在 2–3 月 |
| 額度與花費帳本 | `router/usage.py`、`router/attribution.py` | 整體用量；分開主人自己用的和平台用的；讀不到的直接說讀不到 | 可用；Muse 讀取被拒 |
| 交付證據 | `router/outcomes.py`、`evals/` | 記錄每件派出的工作結果（通過／重做／升級），重做率高的類型直接交給強模型；評測題格式 | 部分：結果目前手動記錄；以測試判定交付的任務紀錄還沒做（#59，1 月） |
| 私密／一般分開 | `src/ai_workbench/scopes/` | 兩個 OpenClaw 代理、各自記憶；稽核八條外洩路徑 | 筆電上線、稽核 0 錯誤；隔離驗收（#48）未做 |
| 記憶：一件事一行 | `plugins/facts/` | 主人說過的事一條一行，每則訊息只帶相關的幾條（[facts.md](facts.md)、ADR 0028） | 雲端用真的 OpenClaw 和假模型驗過；筆電未裝 |
| 祕書 | `src/ai_workbench/secretary/` | 早報、沒新事不花額度、追蹤承諾、預先授權規則、ntfy 推播 | 筆電運行中 |
| 手機小窗 | `src/ai_workbench/panel/` | 手機上看等你決定的事、額度、工作進度、承諾；只看不改（[ADR 0024](adr/0024-phone-panel-looks-first.md)） | 完成，還沒裝到筆電 |
| 自我修復 | `src/ai_workbench/doctor/` | 每 5 分鐘健康檢查、分級修復、只把做不到的那一步交給主人 | 筆電運行中 |
| 拒答改派 | `evals/refusal.py`、`router/legality.py` | 量出哪個訂閱模型過度拒答，合法要求改派；合法性是硬底線 | 可用；付費通道預設關 |
| 團隊模式 | `skills/team-mode/` | 主導、在 worktree 實作、另一家審查、以測試為準 | 筆電試用 Orca 通過後縮成銜接用（ADR 0018） |

## 設計原則

1. 現成的做得好就直接用；內建功能先實測才依賴，測不過就換（ntfy、doctor 都是這樣換來的）。
2. 只用各家官方允許的登入方式與用途；自動派工前每家先查條款。
3. 讀過外部內容的任務只產出草稿；對外動作（寄送、合併、push）由程式擋住，等主人同意。
4. 不修改 OpenClaw、Orca 本體；擴充放 `plugins/`、`skills/`。
5. 公開 repo 只放程式與範本；記憶、帳本、真實設定、評測題目在私有 repo（[data-boundary](data-boundary.md)）。
6. 客製化優先：每條規則都可設定，並有合理預設。
